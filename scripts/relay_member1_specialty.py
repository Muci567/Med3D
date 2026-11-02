"""Optional memory-only relay when server Internet is slow. Assets stay on SSH host.

No image, annotation, checkpoint or download chunk is written to the client disk.
Only fixed public specialty assets are accepted; the server keeps their hashes.
"""
import argparse
from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
from pathlib import PurePosixPath
import shlex
import subprocess
import urllib.request
import zipfile

from scripts.fetch_han_validation import ANNOTATIONS, RemoteZip, SIZE, URL

RECEIVER = r'''
import hashlib,json,pathlib,sys
path=pathlib.Path(sys.argv[1]); expected=int(sys.argv[2]); source=sys.argv[3]
path.parent.mkdir(parents=True,exist_ok=True)
partial=path.with_name(path.name+'.relay.part')
digest=hashlib.sha256(); size=0
with partial.open('wb') as stream:
    while data:=sys.stdin.buffer.read(1048576):
        size+=len(data)
        if size>expected:raise ValueError('Oversized asset')
        digest.update(data);stream.write(data)
if size!=expected:raise ValueError('Incomplete asset')
result={'path':str(path),'bytes':size,'sha256':digest.hexdigest(),'source':source}
if path.exists():
    previous_digest=hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1048576),b''):previous_digest.update(chunk)
    previous=previous_digest.hexdigest()
    if previous!=result['sha256']:raise ValueError('Refusing to replace a changed server asset')
    partial.unlink()
else:partial.replace(path)
print(json.dumps(result),flush=True)
'''


def send(host, python, path, count, source, chunks):
    command = " ".join(shlex.quote(value) for value in (python, "-c", RECEIVER, str(path), str(count), source))
    process = subprocess.Popen(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15",
                                "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=4", host, command],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    digest, size = hashlib.sha256(), 0
    try:
        for data in chunks:
            digest.update(data)
            size += len(data)
            process.stdin.write(data)
        process.stdin.close()
        result, error = process.stdout.read(), process.stderr.read()
        if process.wait(timeout=120):
            raise RuntimeError(error.decode(errors="replace")[-2000:])
        report = json.loads(result)
        if size != count or report["bytes"] != size or report["sha256"] != digest.hexdigest():
            raise ValueError("Relay sender/receiver checksum mismatch.")
        print(json.dumps(report), flush=True)
        return report
    except BaseException as exc:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=10)
        if isinstance(exc, BrokenPipeError):
            detail = process.stderr.read().decode(errors="replace")[-2000:]
            raise RuntimeError("SSH asset receiver closed: " + detail) from exc
        raise


def relay_weight(host, python, workspace, identifier, folder, release):
    url = f"https://github.com/wasserth/TotalSegmentator/releases/download/{release}/{folder}.zip"
    request = urllib.request.Request(url + "?med3d-relay-size=1", headers={"Range": "bytes=0-0"})
    with urllib.request.urlopen(request, timeout=60) as response:
        header = response.headers.get("Content-Range", "")
        if response.status != 206 or not header.startswith("bytes 0-0/") or len(response.read(2)) != 1:
            raise ValueError("Expected exact checkpoint size range.")
        count = int(header.split("/")[1])
        # Resolve the release redirect once, then range-read its CDN. The signed
        # transport URL is ephemeral and deliberately never printed or stored.
        transport = response.geturl()
    if not 1024 < count < 2 * 1024**3:
        raise ValueError("Unexpected checkpoint size.")
    block = 1024 * 1024

    def fetch(start):
        end = min(count, start + block) - 1
        for attempt in range(3):
            try:
                separator = "&" if "?" in transport else "?"
                request = urllib.request.Request(transport + f"{separator}med3d_range={start}", headers={"Range": f"bytes={start}-{end}"})
                with urllib.request.urlopen(request, timeout=60) as response:
                    if response.status != 206 or response.headers.get("Content-Range") != f"bytes {start}-{end}/{count}":
                        raise ValueError("Wrong checkpoint relay range.")
                    data = response.read(end - start + 2)
                if len(data) != end - start + 1:
                    raise ValueError("Short checkpoint relay range.")
                return data
            except (OSError, ValueError):
                if attempt == 2:
                    raise
    pool = ThreadPoolExecutor(max_workers=8)
    pending = deque()
    indices = iter(range(0, count, block))

    def bounded_chunks():
        for _ in range(8):
            start = next(indices, None)
            if start is not None:
                pending.append(pool.submit(fetch, start))
        while pending:
            value = pending.popleft().result()
            start = next(indices, None)
            if start is not None:
                pending.append(pool.submit(fetch, start))
            yield value
    try:
        result = send(host, python, workspace / f"models/totalsegmentator/archives/{folder}.zip", count, url, bounded_chunks())
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
    result["model_id"] = identifier
    return result


def relay_han(host, python, workspace):
    source = {"dataset": "HaN-Seg v1.0", "doi": "10.5281/zenodo.7442914", "archive_url": URL,
              "archive_bytes": SIZE, "upstream_archive_md5": "c3d3070de3034933a63031b73b9cf0fc",
              "full_archive_checksum_verified": False, "selected_cases": [1, 2],
              "selection": "Patient indices fixed before inference; convenience sample, no score selection.",
              "license": "CC-BY-NC-ND-4.0", "citation": "Podobnik et al., Medical Physics 2023, doi:10.1002/mp.16197",
              "training_overlap": "unknown; model training-patient exclusion has not been demonstrated",
              "transport": "memory-only client relay to server; no client asset files", "members": []}
    with zipfile.ZipFile(RemoteZip()) as archive:
        names = ["HaN-Seg/LICENSE.txt", "HaN-Seg/README.md"]
        for number in (1, 2):
            stem = f"case_{number:02d}"
            images = [entry.filename for entry in archive.infolist() if entry.filename.endswith(f"/{stem}/{stem}_IMG_CT.nrrd")]
            if len(images) != 1:
                raise ValueError("Expected exactly one CT for the fixed patient.")
            names.append(images[0])
            parent = images[0].rsplit("/", 1)[0]
            names.extend(f"{parent}/{stem}_OAR_{name}.seg.nrrd" for name in ANNOTATIONS.values())
        for name in names:
            info = archive.getinfo(name)
            if info.file_size > 512 * 1024**2 or not name.startswith("HaN-Seg/") or ".." in PurePosixPath(name).parts:
                raise ValueError("Unexpected public dataset ZIP member.")
            with archive.open(name) as stream:
                result = send(host, python, workspace / "data/han-seg" / name, info.file_size, URL,
                              iter(lambda: stream.read(1024 * 1024), b""))
            source["members"].append({"name": name, "bytes": info.file_size,
                                      "zip_crc32": f"{info.CRC:08x}", "sha256": result["sha256"]})
    raw = json.dumps(source, indent=2).encode()
    # Use a fresh manifest name. The server adopts it only after all assets pass.
    send(host, python, workspace / "data/han-seg/source-relay.json", len(raw), URL, [raw])
    return source


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--python", required=True, help="Absolute private Python executable on the SSH host")
    parser.add_argument("--han-only", action="store_true")
    parser.add_argument("--model-id", type=int, choices=[8, 775, 776], help="Relay one checkpoint only")
    args = parser.parse_args()
    if not args.host or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-" for c in args.host):
        raise ValueError("Use a configured SSH host alias.")
    workspace = PurePosixPath(args.workspace)
    if not workspace.is_absolute() or ".." in workspace.parts:
        raise ValueError("Use an absolute server workspace path.")
    if args.han_only and args.model_id is not None:
        raise ValueError("Choose --han-only or --model-id.")
    # One SSH asset stream at a time avoids exhausting shared-server handshakes.
    with ThreadPoolExecutor(max_workers=1) as pool:
        futures = [] if args.model_id is not None else [pool.submit(relay_han, args.host, args.python, workspace)]
        if not args.han_only:
            for identifier, folder, release in [(775, "Dataset775_head_glands_cavities_492subj", "v2.3.0-weights"),
                                                (776, "Dataset776_headneck_bones_vessels_492subj", "v2.3.0-weights"),
                                                (8, "Dataset008_HepaticVessel", "v2.4.0-weights")]:
                if args.model_id is None or args.model_id == identifier:
                    futures.append(pool.submit(relay_weight, args.host, args.python, workspace, identifier, folder, release))
        errors = []
        for future in as_completed(futures):
            try:
                future.result()
            except Exception as exc:
                errors.append(f"{type(exc).__name__}: {exc}")
                print(errors[-1], flush=True)
        if errors:
            raise RuntimeError("Asset relay incomplete: " + "; ".join(errors))


if __name__ == "__main__":
    main()
