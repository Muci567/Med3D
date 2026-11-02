"""Download a pinned cohort of human-annotated MSD liver CT cases using HTTP ranges."""
import argparse
import hashlib
import json
from pathlib import Path
import tarfile
import urllib.request

SOURCES = Path(__file__).with_name("liver_validation_sources.json")
CHUNK_SIZE = 4 * 1024 * 1024


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_range(url, start, end, total):
    """Never accept HTTP 200: that would download the entire 29 GB archive."""
    for attempt in range(3):
        try:
            request = urllib.request.Request(url + f"?range={start}-{end}",
                                             headers={"Range": f"bytes={start}-{end}"})
            with urllib.request.urlopen(request, timeout=45) as response:
                if response.status != 206 or response.headers.get("Content-Range") != f"bytes {start}-{end}/{total}":
                    raise ValueError("Server did not return the exact requested archive byte range.")
                data = response.read(end - start + 2)
                if len(data) != end - start + 1:
                    raise ValueError("Incomplete or oversized archive byte range.")
                return data
        except (OSError, ValueError):
            if attempt == 2:
                raise


def fetch_member(member, output, url, total):
    destination = output / member["name"]
    if destination.exists():
        if sha256(destination) != member["sha256"]:
            raise ValueError(f"Existing file has a different hash; refusing to replace: {destination}")
        return
    start, size = member["offset"], member["size"]
    header = tarfile.TarInfo.frombuf(read_range(url, start - 512, start - 1, total), "utf-8", "strict")
    if not header.isfile() or header.name != member["name"] or header.size != size:
        raise ValueError("Pinned TAR member name/size does not match; refusing to download.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_name(destination.name + ".part")
    done = partial.stat().st_size if partial.exists() else 0
    if done > size:
        raise ValueError(f"Partial file exceeds expected size; remove it and retry: {partial}")
    with partial.open("ab") as stream:
        while done < size:
            end = min(size, done + CHUNK_SIZE)
            data = read_range(url, start + done, start + end - 1, total)
            stream.write(data)
            stream.flush()
            done = end
            print(f"{member['name']}: {done}/{size} bytes", flush=True)
    if sha256(partial) != member["sha256"]:
        raise ValueError(f"SHA256 mismatch; remove partial file and retry: {partial}")
    partial.replace(destination)


def fetch(output, *, cohort="smoke2"):
    config = json.loads(SOURCES.read_text(encoding="utf-8"))
    if cohort not in config["cohorts"]:
        raise ValueError(f"Unknown cohort: {cohort}")
    selection = config["cohorts"][cohort]
    case_ids = selection["case_ids"]
    names = {"Task03_Liver/dataset.json"} | {
        f"Task03_Liver/{folder}/liver_{case_id}.nii.gz"
        for folder in ("imagesTr", "labelsTr") for case_id in case_ids
    }
    members = [member for member in config["members"] if member["name"] in names]
    if {member["name"] for member in members} != names or len(members) != len(names):
        raise ValueError("Pinned sources must contain exactly one image and annotation per selected case.")
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    for member in members:
        fetch_member(member, output, config["archive_url"], config["archive_bytes"])
    manifest = {
        "schema_version": "1.0", "prediction_labels": [1], "truth_labels": [1, 2],
        "dataset": {
            "name": "Medical Segmentation Decathlon Task03 Liver", "source": "http://medicaldecathlon.com/",
            "mirror": config["archive_url"], "mirror_revision": config["mirror_revision"],
            "license": "CC-BY-SA-4.0", "upstream_split": "training (public human annotations)",
            "purpose": "Small annotated functional validation subset; not an independent test benchmark",
            "cohort": cohort, "selection": selection["selection"],
            "pretrained_training_overlap": "unknown; not established to be held out",
            "target": "whole liver including tumour: reference labels 1 and 2; prediction label 1",
        },
        "cases": [{"case_id": f"msd_liver_{case_id}",
                   "image": f"Task03_Liver/imagesTr/liver_{case_id}.nii.gz",
                   "truth": f"Task03_Liver/labelsTr/liver_{case_id}.nii.gz"} for case_id in case_ids],
    }
    suffix = "" if cohort == "smoke2" else "-10"
    path = output / f"liver-validation{suffix}.json"
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    source = {**config, "selected_cohort": cohort, "members": members}
    (output / f"source{suffix}.json").write_text(json.dumps(source, indent=2), encoding="utf-8")
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("data/msd_liver"))
    parser.add_argument("--cohort", choices=["smoke2", "validation10"], default="smoke2")
    args = parser.parse_args()
    print(fetch(args.output, cohort=args.cohort))
