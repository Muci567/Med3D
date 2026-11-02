"""Prepare pinned specialty data/checkpoints in a private server workspace only."""
import argparse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, as_completed, wait
import json
from pathlib import Path
import re
import time
import urllib.request
import zipfile

from backend.model_adapters import sha256_file
from backend.pipeline import write_json
from scripts.fetch_han_validation import fetch as fetch_han
from scripts.fetch_liver_validation import fetch as fetch_liver


def download_ranges(url, archive, *, workers=8, chunk_bytes=1024 * 1024):
    """Bounded parallel ranges with reusable chunks; never accept a full-body fallback."""
    if type(workers) is not int or not 1 <= workers <= 16 or type(chunk_bytes) is not int or chunk_bytes <= 0:
        raise ValueError("Choose 1..16 workers and a positive chunk size.")
    separator = "&" if "?" in url else "?"
    request = urllib.request.Request(url + f"{separator}med3d-size={time.time_ns()}", headers={"Range": "bytes=0-0"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                match = re.fullmatch(r"bytes 0-0/(\d+)", response.headers.get("Content-Range", ""))
                if response.status != 206 or not match:
                    raise ValueError("Checkpoint server must support exact byte ranges.")
                total = int(match[1])
                transport = response.geturl()
                if not 1024 < total < 2 * 1024**3 or len(response.read(2)) != 1:
                    raise ValueError("Unexpected checkpoint archive size.")
            break
        except OSError:
            if attempt == 2:
                raise
    chunks = archive.with_suffix(".zip.chunks")
    chunks.mkdir(parents=True, exist_ok=True)
    identity = {"url": url, "bytes": total, "chunk_bytes": chunk_bytes}
    index = chunks / "source.json"
    if index.exists() and json.loads(index.read_text()) != identity:
        raise ValueError("Existing range chunks belong to a different source.")
    write_json(index, identity)

    def get(start):
        end = min(total, start + chunk_bytes) - 1
        file = chunks / str(start)
        sidecar = chunks / f"{start}.json"
        if file.exists() and sidecar.exists():
            digest = json.loads(sidecar.read_text())
            if file.stat().st_size == end - start + 1 and sha256_file(file) == digest["sha256"]:
                return file
            raise ValueError("A completed checkpoint chunk was changed.")
        for attempt in range(3):
            try:
                separator = "&" if "?" in transport else "?"
                request = urllib.request.Request(transport + f"{separator}med3d_range={start}", headers={"Range": f"bytes={start}-{end}"})
                with urllib.request.urlopen(request, timeout=60) as response:
                    if response.status != 206 or response.headers.get("Content-Range") != f"bytes {start}-{end}/{total}":
                        raise ValueError("Checkpoint server returned a different byte range.")
                    data = response.read(end - start + 2)
                if len(data) != end - start + 1:
                    raise ValueError("Incomplete checkpoint range.")
                partial = file.with_suffix(".part")
                partial.write_bytes(data)
                partial.replace(file)
                write_json(sidecar, {"sha256": sha256_file(file)})
                print(archive.name, end + 1, "/", total, flush=True)
                return file
            except (OSError, ValueError):
                if attempt == 2:
                    raise
    # Submit only a bounded window: a failed early chunk must not leave hundreds
    # of queued network requests running while the executor waits to shut down.
    pool = ThreadPoolExecutor(max_workers=workers)
    pending, files, starts = {}, {}, iter(range(0, total, chunk_bytes))
    try:
        for _ in range(workers):
            start = next(starts, None)
            if start is not None:
                pending[pool.submit(get, start)] = start
        while pending:
            finished, _ = wait(pending, return_when=FIRST_COMPLETED)
            for future in finished:
                files[pending.pop(future)] = future.result()
            for _ in finished:
                start = next(starts, None)
                if start is not None:
                    pending[pool.submit(get, start)] = start
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
    partial = archive.with_suffix(".zip.range.part")
    with partial.open("wb") as stream:
        for start in sorted(files):
            stream.write(files[start].read_bytes())
    if partial.stat().st_size != total:
        raise ValueError("Combined checkpoint archive size mismatch.")
    partial.replace(archive)


def prepare_weight(cache, identifier, *, download_workers=4):
    from totalsegmentator.map_tasks_config import TASK_ID_WEIGHTS_CONFIGS
    config = TASK_ID_WEIGHTS_CONFIGS[identifier]
    folder = config["foldername"]
    destination = cache / "nnunet/results"
    if list((destination / folder).glob("**/checkpoint_final.pth")):
        return {"model_id": identifier, "existing": True}
    url = f"https://github.com/wasserth/TotalSegmentator/releases/download/{config['version']}/{folder}.zip"
    archives = cache / "archives"
    archives.mkdir(parents=True, exist_ok=True)
    archive = archives / f"{folder}.zip"
    if not archive.exists():
        download_ranges(url, archive, workers=download_workers)
    # Validate every member before extracting, including CRC, root and traversal.
    destination.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as source:
        if sum(entry.file_size for entry in source.infolist()) > 4 * 1024**3:
            raise ValueError("Unexpectedly large checkpoint archive.")
        for entry in source.infolist():
            target = (destination / entry.filename).resolve()
            if not target.is_relative_to(destination.resolve()) or not target.is_relative_to((destination / folder).resolve()):
                raise ValueError("Unexpected checkpoint member path.")
        if source.testzip() is not None:
            raise ValueError("Checkpoint ZIP CRC failure.")
        source.extractall(destination)
    result = {"model_id": identifier, "url": url, "archive_sha256": sha256_file(archive),
              "weights": [{"path": str(p.relative_to(cache)), "sha256": sha256_file(p)}
                          for p in sorted((destination / folder).glob("**/checkpoint_final.pth"))]}
    if not result["weights"]:
        raise ValueError("Checkpoint archive contains no final weights.")
    write_json(archives / f"{folder}.json", result)
    print("ready model", identifier, flush=True)
    return result


ASSETS = ("model-298", "model-775", "model-776", "model-8", "han-data", "liver-data")


def prepare(workspace, *, assets=ASSETS, download_workers=4, asset_workers=2):
    if not assets or len(set(assets)) != len(assets) or not set(assets) <= set(ASSETS):
        raise ValueError("Choose unique supported assets.")
    if type(asset_workers) is not int or not 1 <= asset_workers <= 6:
        raise ValueError("Choose 1..6 asset workers.")
    if type(download_workers) is not int or not 1 <= download_workers <= 16:
        raise ValueError("Choose 1..16 download workers.")
    workspace = Path(workspace).resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    cache = workspace / "models/totalsegmentator"
    # Separate source directories. Nothing is downloaded to the Windows checkout.
    with ThreadPoolExecutor(max_workers=asset_workers) as pool:
        futures = {}
        for name in assets:
            if name.startswith("model-"):
                future = pool.submit(prepare_weight, cache, int(name.split("-")[1]), download_workers=download_workers)
            elif name == "han-data":
                future = pool.submit(fetch_han, workspace / "data/han-seg")
            else:
                future = pool.submit(fetch_liver, workspace / "data/msd_liver", cohort="smoke2")
            futures[future] = name
        progress = {"status": "preparing", "assets": {name: {"status": "running"} for name in futures.values()}}
        write_json(workspace / "specialty-preparation-progress.json", progress)
        results, errors = [], []
        for future in as_completed(futures):
            name = futures[future]
            try:
                result = future.result()
                progress["assets"][name] = {"status": "ready"}
                if name.startswith("model-"):
                    results.append(result)
            except Exception as exc:
                errors.append(name)
                progress["assets"][name] = {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}
            temporary = workspace / "specialty-preparation-progress.json.tmp"
            write_json(temporary, progress)
            temporary.replace(workspace / "specialty-preparation-progress.json")
            print(name, progress["assets"][name], flush=True)
    progress["status"] = "failed" if errors else "ready"
    write_json(workspace / "specialty-preparation-progress.json", progress)
    if errors:
        raise RuntimeError("Preparation incomplete: " + ", ".join(errors))
    write_json(workspace / "specialty-preparation.json", {"weights": results, "status": "ready"})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--assets", choices=ASSETS, nargs="+", default=list(ASSETS))
    parser.add_argument("--download-workers", type=int, default=4)
    parser.add_argument("--asset-workers", type=int, default=2)
    args = parser.parse_args()
    prepare(args.workspace, assets=args.assets, download_workers=args.download_workers, asset_workers=args.asset_workers)
