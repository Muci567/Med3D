"""Prepare pinned specialty data/checkpoints in a private server workspace only."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import urllib.request
import zipfile

from backend.model_adapters import sha256_file
from backend.pipeline import write_json
from scripts.fetch_han_validation import fetch as fetch_han
from scripts.fetch_liver_validation import fetch as fetch_liver


def download_ranges(url, archive, *, workers=8, chunk_bytes=1024 * 1024):
    """Bounded parallel ranges with reusable chunks; never accept a full-body fallback."""
    request = urllib.request.Request(url + "?med3d-size=1", headers={"Range": "bytes=0-0"})
    with urllib.request.urlopen(request, timeout=60) as response:
        match = re.fullmatch(r"bytes 0-0/(\d+)", response.headers.get("Content-Range", ""))
        if response.status != 206 or not match:
            raise ValueError("Checkpoint server must support exact byte ranges.")
        total = int(match[1])
        transport = response.geturl()
        if not 1024 < total < 2 * 1024**3 or len(response.read(2)) != 1:
            raise ValueError("Unexpected checkpoint archive size.")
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
    with ThreadPoolExecutor(max_workers=workers) as pool:
        files = list(pool.map(get, range(0, total, chunk_bytes)))
    partial = archive.with_suffix(".zip.range.part")
    with partial.open("wb") as stream:
        for file in files:
            stream.write(file.read_bytes())
    if partial.stat().st_size != total:
        raise ValueError("Combined checkpoint archive size mismatch.")
    partial.replace(archive)


def prepare_weight(cache, identifier):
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
        download_ranges(url, archive)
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


def prepare(workspace):
    workspace = Path(workspace).resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    cache = workspace / "models/totalsegmentator"
    # Separate source directories. Nothing is downloaded to the Windows checkout.
    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = [pool.submit(prepare_weight, cache, identifier) for identifier in (775, 776, 8)]
        data_han = pool.submit(fetch_han, workspace / "data/han-seg")
        data_liver = pool.submit(fetch_liver, workspace / "data/msd_liver", cohort="smoke2")
        results = [future.result() for future in futures]
        data_han.result()
        data_liver.result()
    write_json(workspace / "specialty-preparation.json", {"weights": results, "status": "ready"})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    prepare(parser.parse_args().workspace)
