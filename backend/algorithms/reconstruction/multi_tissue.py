"""Atomic batch reconstruction of existing labels, not automatic AI segmentation."""
import json
from pathlib import Path
import tempfile

import numpy as np

from backend.io_formats.images import read_image
from backend.io_formats.images import write_image
from backend.algorithms.volume import ImageVolume
from backend.algorithms.reconstruction.pipeline import run_reconstruction


def reconstruct_tissues(mask_path, output_dir, *, label_ids=None, source_version=None, case_info=None):
    volume = read_image(mask_path, kind="label")
    ids = list(label_ids) if label_ids is not None else [int(i) for i in np.unique(volume.data) if i]
    if not ids or any(isinstance(i, (bool, np.bool_)) or not isinstance(i, (int, np.integer)) or not 1 <= i <= 255 for i in ids) or len(set(ids)) != len(ids):
        raise ValueError("Require distinct positive labels")
    ids = [int(i) for i in ids]
    counts = {i: int(np.count_nonzero(volume.data == i)) for i in ids}
    missing = [i for i in ids if counts[i] == 0]
    if missing:
        raise ValueError(f"Selected labels are empty: {missing}")
    target = Path(output_dir).resolve()
    if target.exists() and any(target.iterdir()):
        raise ValueError("Batch output must be empty")
    target.parent.mkdir(parents=True, exist_ok=True)
    metadata_path = Path(mask_path).parent / "label.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8")).get("labels", {}) if metadata_path.exists() else {}
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".tissues-") as tmp:
        stage = Path(tmp) / "batch"
        stage.mkdir()
        tissues = []
        for label in ids:
            result = run_reconstruction(mask_path, stage / f"label_{label}", label_id=label,
                                        source_version=source_version, case_info=case_info)
            separated = ImageVolume(np.where(volume.data == label, label, 0).astype(np.uint8),
                                    volume.affine, volume.modality, volume.intensity_unit, "label", volume.history)
            write_image(separated, stage / f"label_{label}" / "mask.nii.gz")
            if metadata:
                (stage / f"label_{label}" / "label.json").write_text(json.dumps({"labels": {
                    key: value for key, value in metadata.items() if key in {"0", str(label)}
                }}, ensure_ascii=False, indent=2), encoding="utf-8")
            tissues.append({"label_id": label, "name": metadata.get(str(label), {}).get("name", f"label_{label}"),
                            "voxel_count": counts[label], "volume_mm3": counts[label] * volume.voxel_volume_mm3,
                            "mask": f"label_{label}/mask.nii.gz",
                            "quality_check": result["manifest"]["lods"]["mid"]["quality_check"],
                            "manifest": f"label_{label}/model_manifest.json",
                            "model": f"label_{label}/model_mid.stl"})
        manifest = {"coordinate_system": "RAS", "unit": "mm", "source_version": source_version,
                    "method": "separate existing labels", "source_grid": volume.metadata(), "tissues": tissues}
        (stage / "tissues.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        if target.exists():
            target.rmdir()
        stage.rename(target)
    return manifest
