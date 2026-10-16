"""Fetch a pinned upstream CT regression sample; no patient dataset signup needed."""
import argparse
import hashlib
import json
from pathlib import Path
import urllib.request

COMMIT = "a026545ece6708b0160068fb35e960d986cdcf34"
URL = f"https://raw.githubusercontent.com/wasserth/TotalSegmentator/{COMMIT}/tests/reference_files/example_ct.nii.gz"
SHA256 = "dbd3ae6d614d1d7ef3a46925c30c70038ed52da6b37fdd6afdc7b9b71387e3e1"


def fetch(output):
    output = Path(output)
    image = output / "example_ct.nii.gz"
    if image.exists():
        raw = image.read_bytes()
    else:
        with urllib.request.urlopen(URL, timeout=60) as response:
            raw = response.read()
    if hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError("Sample hash mismatch; refusing to use or replace the file.")
    output.mkdir(parents=True, exist_ok=True)
    if not image.exists():
        image.write_bytes(raw)
    manifest = {
        "repository": "https://github.com/wasserth/TotalSegmentator", "commit": COMMIT,
        "url": URL, "sha256": SHA256, "bytes": len(raw),
        "purpose": "Upstream regression sample for functional smoke tests only",
        "independent_ground_truth": False,
        "license_note": "Repository code is Apache-2.0; no separate per-file data license is asserted here.",
    }
    (output / "source.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return image


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("data/public_example"))
    args = parser.parse_args()
    print(fetch(args.output))
