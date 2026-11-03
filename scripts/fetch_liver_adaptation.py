"""Extend the fixed MSD cohort on the server; verify TAR ranges before pinning new hashes."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import gzip
import json
from pathlib import Path
import tarfile

from backend.algorithms.volume import assert_same_grid
from backend.io_formats.images import read_image
from backend.model_adapters import sha256_file
from backend.pipeline import write_json
from scripts.fetch_liver_validation import read_range, fetch_member, CHUNK_SIZE

SOURCES = Path(__file__).with_name("liver_adaptation_sources.json")

def fetch(workspace, *, sources_path=None, preparation_name="opt-liver-006-preparation-v1",
          verified_name="adaptation-source-verified.json"):
    workspace = Path(workspace).resolve()
    manifest_path = Path(sources_path) if sources_path else SOURCES
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    data = workspace / "data/msd_liver"
    if Path(preparation_name).name != preparation_name or Path(verified_name).name != verified_name:
        raise ValueError("Preparation and receipt names must be basenames.")
    verified = data / verified_name
    if verified.exists():
        old = json.loads(verified.read_text())
        if old["input_manifest_sha256"] != sha256_file(manifest_path):
            raise ValueError("Verified data belongs to another registered source manifest.")
        for member in old["members"]:
            if sha256_file(data / member["name"]) != member["sha256"]:
                raise ValueError("A verified source file changed.")
        return verified
    preparation = workspace / "results" / preparation_name
    preparation.mkdir(parents=True, exist_ok=False)
    (preparation / "source-plan.json").write_bytes(manifest_path.read_bytes())
    progress = {"status": "preparing", "assets": {}, "errors": []}

    def fetch_one(member):
        if member.get("sha256"):
            fetch_member(member, data, manifest["archive_url"], manifest["archive_bytes"])
            return member
        destination = data / member["name"]
        if destination.exists():
            raise ValueError("Unregistered existing new source will not be overwritten or silently trusted.")
        offset, size = member["offset"], member["size"]
        header = tarfile.TarInfo.frombuf(read_range(manifest["archive_url"], offset - 512, offset - 1, manifest["archive_bytes"]), "utf-8", "strict")
        if not header.isfile() or header.name != member["name"] or header.size != size:
            raise ValueError("Pinned TAR member differs.")
        destination.parent.mkdir(parents=True, exist_ok=True)
        partial = destination.with_name(destination.name + ".adaptation.part")
        done = partial.stat().st_size if partial.exists() else 0
        if done > size:
            raise ValueError("Partial file is oversized.")
        with partial.open("ab") as stream:
            while done < size:
                stop = min(size, done + CHUNK_SIZE)
                stream.write(read_range(manifest["archive_url"], offset + done, offset + stop - 1, manifest["archive_bytes"]))
                stream.flush()
                done = stop
                print(member["name"], done, "/", size, flush=True)
        # Reading through gzip's trailer validates CRC and uncompressed size.
        with gzip.open(partial, "rb") as stream:
            while stream.read(1024 * 1024):
                pass
        digest = sha256_file(partial)
        receipt = {**member, "sha256": digest, "source_manifest_sha256": sha256_file(manifest_path)}
        write_json(preparation / (Path(member["name"]).parent.name + "-" + Path(member["name"]).name + ".json"), receipt)
        partial.replace(destination)
        return receipt

    records = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(fetch_one, member): member for member in manifest["members"]}
        for future in as_completed(futures):
            name = futures[future]["name"]
            try:
                records.append(future.result())
                progress["assets"][name] = "ready"
            except Exception as exc:
                progress["assets"][name] = str(exc)
                progress["errors"].append(name)
            temporary = preparation / "state.json.tmp"
            write_json(temporary, progress)
            temporary.replace(preparation / "state.json")
    if progress["errors"]:
        progress["status"] = "failed"
        write_json(preparation / "state.json", progress)
        raise RuntimeError("Adaptation preparation failed; original attempt preserved.")
    for patient in manifest["additional_patients"]:
        image = read_image(data / f"Task03_Liver/imagesTr/liver_{patient}.nii.gz", modality="CT")
        truth = read_image(data / f"Task03_Liver/labelsTr/liver_{patient}.nii.gz", kind="label")
        assert_same_grid(image, truth)
        import numpy as np
        if not set(np.unique(truth.data)) <= {0, 1, 2}:
            raise ValueError("Unexpected human annotation labels.")
    final = {**manifest, "input_manifest_sha256": sha256_file(manifest_path), "members": sorted(records, key=lambda m: m["name"])}
    with verified.open("x", encoding="utf-8") as stream:
        json.dump(final, stream, indent=2)
    progress.update(status="ready", verified_manifest_sha256=sha256_file(verified))
    write_json(preparation / "state.json", progress)
    return verified


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    print(fetch(parser.parse_args().workspace))
