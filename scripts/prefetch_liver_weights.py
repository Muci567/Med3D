"""Resume parallel downloads of the two official fast-CT liver model archives."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
from pathlib import Path
import urllib.request
import zipfile

BASE = "https://github.com/wasserth/TotalSegmentator/releases/download/v2.0.0-weights/"
ARCHIVES = {
    "Dataset297_TotalSegmentator_total_3mm_1559subj": 135386075,
    "Dataset298_TotalSegmentator_total_6mm_1559subj": 134827240,
}
PART_SIZE = 2 * 1024 * 1024


def download_part(job):
    name, size, start, part = job
    end = min(size, start + PART_SIZE) - 1
    expected = end - start + 1
    if part.exists() and part.stat().st_size == expected:
        return part
    url = BASE + name + ".zip"
    error = None
    for _ in range(3):
        try:
            request = urllib.request.Request(url, headers={"Range": f"bytes={start}-{end}"})
            with urllib.request.urlopen(request, timeout=60) as response:
                if response.status != 206 or response.headers.get("Content-Range") != f"bytes {start}-{end}/{size}":
                    raise RuntimeError("Server did not honor the requested byte range.")
                data = response.read()
            if len(data) != expected:
                raise RuntimeError("Incomplete model archive chunk.")
            part.write_bytes(data)
            return part
        except (OSError, RuntimeError) as exc:
            error = exc
    raise RuntimeError(f"Failed to download {name} at {start}: {error}")


def fetch(cache, downloads, workers):
    cache, downloads = Path(cache).resolve(), Path(downloads).resolve()
    results = cache / "nnunet" / "results"
    results.mkdir(parents=True, exist_ok=True)
    downloads.mkdir(parents=True, exist_ok=True)
    active = {name: size for name, size in ARCHIVES.items() if not (results / name).exists()}
    jobs = [(name, size, start, downloads / f"{name}.{start}.part")
            for name, size in active.items() for start in range(0, size, PART_SIZE)]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending = [pool.submit(download_part, job) for job in jobs]
        for index, future in enumerate(as_completed(pending), 1):
            future.result()
            if index % 8 == 0 or index == len(jobs):
                print(f"Downloaded/resumed chunks: {index}/{len(jobs)}", flush=True)
    records = []
    for name, size in active.items():
        archive = downloads / (name + ".zip")
        digest = hashlib.sha256()
        with archive.open("wb") as output:
            for start in range(0, size, PART_SIZE):
                data = (downloads / f"{name}.{start}.part").read_bytes()
                output.write(data)
                digest.update(data)
        with zipfile.ZipFile(archive) as z:
            for entry in z.infolist():
                path = (results / entry.filename).resolve()
                if not path.is_relative_to(results) or Path(entry.filename).parts[0] != name:
                    raise ValueError("Unexpected path in model archive.")
            if z.testzip() is not None:
                raise ValueError("Model archive CRC check failed.")
            z.extractall(results)
        records.append({"model": name, "url": BASE + name + ".zip", "sha256": digest.hexdigest(), "bytes": size})
        print(f"Validated and extracted {name}", flush=True)
    manifest = downloads / "download_manifest.json"
    if manifest.exists():
        prior = json.loads(manifest.read_text(encoding="utf-8"))
        records = prior + [r for r in records if r["model"] not in {x["model"] for x in prior}]
    manifest.write_text(json.dumps(records, indent=2), encoding="utf-8")
    return records


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=Path("models/totalsegmentator"))
    parser.add_argument("--downloads", type=Path, default=Path("third_party_cache/weights"))
    parser.add_argument("--workers", type=int, choices=range(1, 13), default=8)
    args = parser.parse_args()
    fetch(args.cache, args.downloads, args.workers)
