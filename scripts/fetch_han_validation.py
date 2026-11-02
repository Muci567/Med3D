"""Fetch a preselected HaN-Seg human-labelled CT cohort on a server via ZIP ranges.

Only selected CT/annotation files are downloaded, not the 4.9 GB archive or MRI.
Do not redistribute the original or converted dataset; see CC-BY-NC-ND-4.0.
"""
import argparse
import io
import json
from pathlib import Path
import urllib.request
import zipfile

from scripts.fetch_liver_validation import sha256

URL = "https://zenodo.org/records/7442914/files/HaN-Seg.zip?download=1"
SIZE = 4938848306
BLOCK = 4 * 1024 * 1024
ANNOTATIONS = {"optic_nerve_left": "OpticNrv_L", "optic_nerve_right": "OpticNrv_R",
               "parotid_gland_left": "Parotid_L", "parotid_gland_right": "Parotid_R",
               "submandibular_gland_left": "Glnd_Submand_L", "submandibular_gland_right": "Glnd_Submand_R"}


class RemoteZip(io.RawIOBase):
    """Strict bounded range reads; HTTP 200 is rejected before reading its body."""
    def __init__(self, url=URL, size=SIZE):
        self.url, self.size, self.position = url, size, 0
        self.cache_start, self.cache = 0, b""

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=0):
        position = offset if whence == 0 else self.position + offset if whence == 1 else self.size + offset if whence == 2 else -1
        if position < 0:
            raise ValueError("Invalid remote ZIP seek.")
        self.position = position
        return position

    def read(self, count=-1):
        count = self.size - self.position if count < 0 else min(count, self.size - self.position)
        if count <= 0:
            return b""
        # zipfile normally requests <=64 KiB, but cache four MiB for streamed files.
        if not (self.cache_start <= self.position and self.position + count <= self.cache_start + len(self.cache)):
            start = self.position
            end = min(self.size, start + max(count, BLOCK)) - 1
            for attempt in range(3):
                try:
                    suffix = ("&" if "?" in self.url else "?") + f"range={start}-{end}" + (f"&retry={attempt}" if attempt else "")
                    request = urllib.request.Request(self.url + suffix, headers={"Range": f"bytes={start}-{end}"})
                    with urllib.request.urlopen(request, timeout=60) as response:
                        if response.status != 206 or response.headers.get("Content-Range") != f"bytes {start}-{end}/{self.size}":
                            raise ValueError("Server did not return the exact requested ZIP range.")
                        data = response.read(end - start + 2)
                    if len(data) != end - start + 1:
                        raise ValueError(f"Incomplete or oversized ZIP range {start}-{end}: expected {end-start+1}, got {len(data)}.")
                    break
                except (OSError, ValueError):
                    if attempt == 2:
                        raise
            self.cache_start, self.cache = start, data
        offset = self.position - self.cache_start
        result = self.cache[offset:offset + count]
        self.position += len(result)
        return result


def fetch(output, *, cases=(1, 2)):
    if not cases or len(set(cases)) != len(cases) or any(type(i) is not int or not 1 <= i <= 42 for i in cases):
        raise ValueError("Choose unique HaN-Seg patient indices 1..42.")
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    index_path = output / "source.json"
    known = {}
    for index in (index_path, output / "source-relay.json"):
        if not index.exists():
            continue
        old = json.loads(index.read_text(encoding="utf-8"))
        if old.get("doi") != "10.5281/zenodo.7442914" or old.get("archive_bytes") != SIZE:
            raise ValueError("Existing source manifest belongs to a different dataset.")
        for entry in old["members"]:
            previous = known.get(entry["name"])
            if previous is not None and previous["sha256"] != entry["sha256"]:
                raise ValueError("Server source manifests disagree on a member hash.")
            known[entry["name"]] = entry
    source = {"dataset": "HaN-Seg v1.0", "doi": "10.5281/zenodo.7442914", "archive_url": URL,
              "archive_bytes": SIZE, "upstream_archive_md5": "c3d3070de3034933a63031b73b9cf0fc",
              "full_archive_checksum_verified": False, "selected_cases": list(cases),
              "selection": "Patient indices fixed before inference; convenience sample, no score selection.",
              "license": "CC-BY-NC-ND-4.0", "citation": "Podobnik et al., Medical Physics 2023, doi:10.1002/mp.16197",
              "training_overlap": "unknown; model training-patient exclusion has not been demonstrated",
              "members": []}
    with zipfile.ZipFile(RemoteZip()) as archive:
        selected = ["HaN-Seg/LICENSE.txt", "HaN-Seg/README.md"]
        for number in cases:
            stem = f"case_{number:02d}"
            # Discover exact set directory from the pinned archive, not a guessed path.
            images = [entry.filename for entry in archive.infolist() if entry.filename.endswith(f"/{stem}/{stem}_IMG_CT.nrrd")]
            if len(images) != 1:
                raise ValueError("Expected exactly one CT for the selected patient.")
            selected.append(images[0])
            parent = images[0].rsplit("/", 1)[0]
            selected.extend(f"{parent}/{stem}_OAR_{name}.seg.nrrd" for name in ANNOTATIONS.values())
        if sum(archive.getinfo(name).file_size for name in selected) > 1024**3:
            raise ValueError("Selected download exceeds one GiB; use smaller cohorts.")
        for name in selected:
            info = archive.getinfo(name)
            destination = output / name
            if destination.exists():
                if (name not in known or sha256(destination) != known[name]["sha256"]
                        or known[name].get("bytes") != info.file_size
                        or known[name].get("zip_crc32") != f"{info.CRC:08x}"):
                    raise ValueError("Existing file is unverified or changed; refusing overwrite: " + str(destination))
            else:
                destination.parent.mkdir(parents=True, exist_ok=True)
                partial = destination.with_name(destination.name + ".part")
                with archive.open(name) as src, partial.open("wb") as dst:
                    while chunk := src.read(BLOCK):
                        dst.write(chunk)
                # zipfile verifies CRC32 during a complete read, before publishing.
                if partial.stat().st_size != info.file_size:
                    raise ValueError("Extracted member size mismatch.")
                partial.replace(destination)
            source["members"].append({"name": name, "bytes": info.file_size, "zip_crc32": f"{info.CRC:08x}",
                                      "sha256": sha256(destination)})
            temporary = output / "source.json.tmp"
            temporary.write_text(json.dumps(source, indent=2), encoding="utf-8")
            temporary.replace(index_path)
            print(name, info.file_size, flush=True)
    return source


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cases", type=int, nargs="+", default=[1, 2])
    args = parser.parse_args()
    fetch(args.output, cases=args.cases)
