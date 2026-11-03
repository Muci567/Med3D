"""Publish research tumour masks using the same immutable contract as editing.

This changes packaging only. Label 1 remains an experimental tumour candidate,
separate from both whole-liver label 1 and the production specialty dictionary.
"""
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import numpy as np

from backend.algorithms.segmentation_diagnostics import mask_quality
from backend.algorithms.volume import assert_same_grid
from backend.io_formats.images import read_image, write_image
from backend.model_adapters import sha256_file
from backend.pipeline import git_revision, volume_digest, write_json

FILES = ["mask.nii.gz", "label.json", "quality.json", "run.json"]
SCOPE = "experimental-liver-tumour-binary-v1"


def publish_tuned_liver(source, mask, output_dir, *, provenance, runtime=None, existing_workspace=False):
    """Publish four files, run.json last. Existing final files are never replaced.

    existing_workspace is for the predictor's own directory of intermediate
    crops/logs only. Converters must use a new directory (the default).
    """
    output = Path(output_dir)
    if output.exists() and not existing_workspace:
        raise FileExistsError(f"Choose a new output directory: {output}")
    if any((output / name).exists() for name in FILES):
        raise FileExistsError("A handoff file already exists; refusing to overwrite it.")
    if source.modality != "CT" or mask.kind != "label":
        raise ValueError("Research handoff requires CT and a label volume.")
    assert_same_grid(source, mask)
    if not np.isin(mask.data, [0, 1]).all():
        raise ValueError("Experimental tumour mask must contain only labels 0 and 1.")
    provenance = deepcopy(provenance)
    if provenance.get("algorithm") != "supervised-liver-tumour-prototype" or provenance.get("human_annotation_input") is not False:
        raise ValueError("Expected recorded inference without human annotation input.")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".research-handoff-", dir=output.parent) as temporary:
        stage = Path(temporary)
        write_image(mask, stage / "mask.nii.gz")
        saved = read_image(stage / "mask.nii.gz", kind="label", modality="CT")
        assert_same_grid(source, saved)
        if not np.array_equal(mask.data, saved.data):
            raise ValueError("Saved research mask differs from the prediction.")
        identity = bool(np.allclose(source.affine, np.eye(4)))
        count = int(np.count_nonzero(saved.data))
        target = {"label_id": 1, "name": "liver_tumor_candidate", "display_name": "肝肿瘤候选（实验，需人工确认）",
                  "category": "experimental_tumour", "voxel_count": count,
                  "volume_mm3": count * saved.voxel_volume_mm3, "volume_ml": count * saved.voxel_volume_mm3 / 1000}
        quality = {"1": {**mask_quality(saved, label_ids=[1]), "empty_result": not bool(count),
                         "manual_review_required": True, "identity_geometry": identity,
                         "geometry_note": "Source identity affine; verify scanner geometry before physical measurements." if identity else None,
                         "empty_result_note": "An empty AI result does not establish absence of tumour."}}
        write_json(stage / "label.json", {"dict_version": "1.0", "task": "research-liver-tumour",
                   "scope": SCOPE, "research_only": True, "labels": {
                       "0": {"name": "background", "color": [0, 0, 0, 0]},
                       "1": {"name": target["name"], "display_name": target["display_name"],
                             "category": target["category"], "color": [245, 150, 45, 255]}}})
        write_json(stage / "quality.json", quality)
        report = {**provenance, "schema_version": "1.1", "run_id": str(uuid4()), "status": "success",
                  "created_at_utc": datetime.now(timezone.utc).isoformat(), "method": "research-liver-tumour",
                  "source": source.metadata(), "result": saved.metadata(), "source_grid_restored": True,
                  "source_volume_sha256": volume_digest(source), "mask_volume_sha256": volume_digest(saved),
                  "target": target, "targets": [target], "quality": quality,
                  "model": {"adapter": "supervised-liver-tumour-prototype", "research_only": True,
                            "label_scope": SCOPE, "provenance": provenance},
                  "research_only": True, "manual_review_required": True, "label_scope": SCOPE,
                  "inference_provenance": provenance, "gpu": deepcopy(runtime),
                  "raw_probabilities_threshold": "two-class argmax, no tuned threshold",
                  "empty_result": not bool(count), "git": git_revision(), "files": FILES,
                  "accuracy_validation": "Not established; frozen extra-patient audit failed. Packaging and manual editing are not accuracy evidence.",
                  "file_sha256": {name: sha256_file(stage / name) for name in FILES if name != "run.json"}}
        write_json(stage / "run.json", report)
        output.mkdir(exist_ok=existing_workspace)
        published = []
        try:
            for name in FILES:
                destination = output / name
                with destination.open("xb") as stream:
                    published.append(destination)
                    stream.write((stage / name).read_bytes())
        except Exception:
            for path in published:
                path.unlink(missing_ok=True)
            if not existing_workspace:
                # Remove only our empty directory; preserve any competing file.
                try:
                    output.rmdir()
                except OSError:
                    pass
            raise
    return report


def adapt_recorded_tuned_liver(image_path, run_dir, output_dir):
    """Adapt a recorded successful legacy/current inference without rerunning AI.

    Verify its pinned source file and all three output hashes, retain the old
    run unchanged, and retain its original metadata as explicit provenance.
    """
    run_dir = Path(run_dir)
    report = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    if report.get("status") != "success" or report.get("algorithm") != "supervised-liver-tumour-prototype":
        raise ValueError("Expected a successful recorded tuned-liver inference.")
    if sha256_file(image_path) != report.get("input_sha256"):
        raise ValueError("Source image differs from the recorded input SHA256.")
    hashes = report.get("file_sha256") if isinstance(report.get("files"), list) else report.get("files")
    if not isinstance(hashes, dict):
        raise ValueError("Recorded inference has no output file hashes.")
    for name in FILES[:3]:
        if sha256_file(run_dir / name) != hashes.get(name):
            raise ValueError(f"Recorded inference output differs: {name}")
    source = read_image(image_path, modality="CT")
    mask = read_image(run_dir / "mask.nii.gz", kind="label", modality="CT")
    provenance = {key: deepcopy(report[key]) for key in (
        "algorithm", "source_study", "source_study_plan_sha256", "checkpoint_sha256", "selected_step",
        "input_sha256", "human_annotation_input", "crop_margin_mm", "production_label_64_modified",
        "accuracy_for_this_patient", "independent_clinical_validation", "selection_source") if key in report}
    provenance["adapted_record"] = {"run_file_sha256": sha256_file(run_dir / "run.json"),
                                    "directory": str(run_dir.resolve()), "inference_repeated": False,
                                    "original_run": report}
    return publish_tuned_liver(source, mask, output_dir, provenance=provenance, runtime=report.get("gpu"))
