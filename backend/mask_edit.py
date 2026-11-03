"""File-level manual edit handoff; publish new immutable runs, never overwrite AI.

Version selection, locks, users, and optimistic concurrency belong to member 3.
This module accepts already-authorized local run directories, not browser paths.
"""
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
from uuid import uuid4

import numpy as np

from backend.algorithms.mask_edit import apply_mask_edits
from backend.algorithms.segmentation_diagnostics import mask_quality
from backend.algorithms.volume import assert_same_grid
from backend.io_formats.images import read_image, write_image
from backend.model_adapters import sha256_file
from backend.pipeline import git_revision, volume_digest, write_json


def _dictionary(value, mask):
    if not isinstance(value, dict) or not isinstance(value.get("labels"), dict):
        raise ValueError("Label dictionary must contain a labels object.")
    labels = value["labels"]
    for key, entry in labels.items():
        if not isinstance(key, str) or not key.isdecimal() or str(int(key)) != key or not 0 <= int(key) <= 255:
            raise ValueError("Label dictionary keys must be canonical strings 0..255.")
        if not isinstance(entry, dict) or not isinstance(entry.get("name"), str) or not entry["name"].strip():
            raise ValueError("Every label requires a nonempty name.")
        color = entry.get("color")
        if not isinstance(color, list) or len(color) != 4 or any(type(c) is not int or not 0 <= c <= 255 for c in color):
            raise ValueError("Every label requires four integer RGBA channels 0..255.")
    required = {str(int(i)) for i in np.unique(mask.data)} | {"0"}
    if not required <= labels.keys():
        raise ValueError("Label dictionary is missing IDs present in the mask or background 0.")
    return deepcopy(value)


def _load_run(directory):
    directory = Path(directory)
    report = json.loads((directory / "run.json").read_text(encoding="utf-8"))
    if not isinstance(report, dict) or report.get("status") != "success" or not report.get("run_id"):
        raise ValueError("Parent must be a successful segmentation/edit run with a run_id.")
    if not report.get("source_volume_sha256"):
        raise ValueError("Parent run has no source volume identity.")
    if not isinstance(report.get("source"), dict) or not isinstance(report.get("result"), dict):
        raise ValueError("Parent run must record source and result geometry.")
    if not isinstance(report.get("lineage", {}), dict) or not isinstance(report.get("file_sha256", {}), dict):
        raise ValueError("Parent lineage and file_sha256 must be objects.")
    mask = read_image(directory / "mask.nii.gz", kind="label",
                      modality=report.get("source", {}).get("modality", "UNKNOWN"))
    if volume_digest(mask) != report.get("mask_volume_sha256"):
        raise ValueError("Parent mask hash differs from run.json; refusing changed input.")
    for geometry in (report["source"], report["result"]):
        if (geometry.get("shape") != list(mask.data.shape)
                or np.asarray(geometry.get("affine")).shape != (4, 4)
                or not np.allclose(geometry["affine"], mask.affine, atol=1e-5, rtol=0)):
            raise ValueError("Parent mask grid differs from source/result in run.json.")
    # Newer runs also protect the label dictionary and quality sidecar. Legacy
    # segmentation runs remain readable through their recorded volume digest.
    hashes = report.get("file_sha256", {})
    for name in ("mask.nii.gz", "label.json", "quality.json"):
        if name in hashes and sha256_file(directory / name) != hashes[name]:
            raise ValueError(f"Parent file hash differs: {name}.")
    dictionary = _dictionary(json.loads((directory / "label.json").read_text(encoding="utf-8")), mask)
    return report, mask, dictionary


def validate_mask_edit(parent_run_dir, operations, *, label_dictionary=None):
    """Dry run for member 3: validate all strokes together before queueing/saving.

    Errors include a zero-based operation index, and no output is published.
    This cannot reserve the current platform version: the eventual save must
    still perform its own source_task_id check and retain drafts on failure.
    """
    parent, mask, original = _load_run(parent_run_dir)
    if not isinstance(operations, list) or not operations:
        raise ValueError("operations must be a nonempty list.")
    current, counts = mask, []
    dictionary = original if label_dictionary is None else label_dictionary
    for index, operation in enumerate(operations):
        try:
            edited = apply_mask_edits(current, [operation])
            _dictionary(dictionary, edited)
            if str(operation["label_id"]) not in dictionary["labels"]:
                raise ValueError("Edited label_id is not registered in the dictionary.")
            counts.append(int(np.count_nonzero(edited.data != current.data)))
            current = edited
        except (ValueError, TypeError, KeyError) as exc:
            error = ValueError(f"Operation {index + 1} failed: {exc}")
            error.operation_index = index
            raise error from exc
    if not original["labels"].keys() <= dictionary["labels"].keys():
        raise ValueError("Editing cannot silently remove registered labels from the dictionary.")
    return {"status": "valid", "source_run_id": parent["run_id"],
            "source_mask_volume_sha256": parent["mask_volume_sha256"],
            "operation_changed_voxels": counts,
            "changed_voxels": int(np.count_nonzero(current.data != mask.data)),
            "preview_only": True, "files_published": False}


def run_mask_edit(parent_run_dir, output_dir, *, operations=None, restore_run_dir=None,
                  label_dictionary=None):
    """Save edits or restore an earlier mask as a new child run.

    A restore must share both the source identity and the original version root.
    New labels can be supplied in a complete label_dictionary. Every edit records
    physical operation coordinates and changed voxel counts. Empty labels remain
    valid saved versions; quality.json flags them and reconstruction must reject
    absent targets. No AI accuracy is inferred from a manually edited mask.
    """
    output = Path(output_dir).resolve()
    if output.exists():
        raise FileExistsError(f"Output already exists; choose a new run directory: {output}")
    parent, mask, original_dictionary = _load_run(parent_run_dir)
    root_id = parent.get("lineage", {}).get("root_run_id", parent["run_id"])
    restored = None
    if restore_run_dir is not None:
        if operations is not None or label_dictionary is not None:
            raise ValueError("Restore cannot be combined with edit operations or a new dictionary.")
        restored, edited, dictionary = _load_run(restore_run_dir)
        if (restored["source_volume_sha256"] != parent["source_volume_sha256"]
                or restored.get("lineage", {}).get("root_run_id", restored["run_id"]) != root_id):
            raise ValueError("Restore must reference the same source and version root.")
        assert_same_grid(mask, edited)
    else:
        edited = apply_mask_edits(mask, operations)
        dictionary = _dictionary(original_dictionary if label_dictionary is None else label_dictionary, edited)
        for operation in operations:
            if str(operation["label_id"]) not in dictionary["labels"]:
                raise ValueError("Edited label_id must have a name and color in the label dictionary.")
        if not original_dictionary["labels"].keys() <= dictionary["labels"].keys():
            raise ValueError("Editing cannot silently remove registered labels from the dictionary.")
    assert_same_grid(mask, edited)
    dictionary = deepcopy(dictionary)
    dictionary["task"] = "manual-restore" if restored else "manual-edit"
    targets = []
    quality = {}
    for key, entry in dictionary["labels"].items():
        label_id = int(key)
        if not label_id:
            continue
        count = int(np.count_nonzero(edited.data == label_id))
        previous = next((target for target in parent.get("targets", []) if target["label_id"] == label_id), {})
        targets.append({**{key: previous[key] for key in ("display_name", "category") if key in previous},
                        "label_id": label_id, "name": entry["name"], "voxel_count": count,
                        "volume_mm3": count * edited.voxel_volume_mm3,
                        "volume_ml": count * edited.voxel_volume_mm3 / 1000})
        quality[key] = mask_quality(edited, label_ids=[label_id])
    changed = int(np.count_nonzero(mask.data != edited.data))
    primary_id = (parent.get("target") or {}).get("label_id")
    primary = next((target for target in targets if target["label_id"] == primary_id), targets[0] if targets else None)
    source_history = deepcopy(parent["result"].get("history", []))
    if restored:
        source_history.append({"op": "manual_restore", "params": {"restored_run_id": restored["run_id"]},
                               "changed_voxels": changed})
    else:
        source_history.extend(deepcopy(list(edited.history[len(mask.history):])))
    geometry = edited.metadata()
    geometry["history"] = source_history
    report = {
        "schema_version": "1.1", "run_id": str(uuid4()), "status": "success",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "method": dictionary["task"], "source": deepcopy(parent["source"]), "result": geometry,
        "original_method": parent.get("original_method", parent["method"]),
        "source_volume_sha256": parent["source_volume_sha256"],
        "mask_volume_sha256": volume_digest(edited), "source_grid_restored": True,
        "target": primary, "targets": targets, "model": deepcopy(parent.get("model")),
        "manually_edited": True, "git": git_revision(),
        "accuracy_validation": "not performed; manual edits are not an independent accuracy evaluation",
        "lineage": {"root_run_id": root_id, "parent_run_id": parent["run_id"],
                    "parent_mask_volume_sha256": parent["mask_volume_sha256"],
                    "parent_label_file_sha256": sha256_file(Path(parent_run_dir) / "label.json"),
                    "restored_from_run_id": restored["run_id"] if restored else None},
        "operations": deepcopy(operations) if operations is not None else [],
        "changed_voxels": changed, "changed_volume_mm3": changed * edited.voxel_volume_mm3,
        "quality": quality, "files": ["mask.nii.gz", "label.json", "quality.json", "run.json"],
    }
    # Editing or restoring a research result does not promote it to a validated
    # production segmentation or erase its inference provenance.
    for key in ("research_only", "manual_review_required", "label_scope", "inference_provenance"):
        if key in parent:
            report[key] = deepcopy(parent[key])
    # Stage all files before reserving a new destination. Exclusive publication
    # protects both old runs and an output concurrently created by another caller.
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".mask-edit-", dir=output.parent) as staging:
        stage = Path(staging)
        write_image(edited, stage / "mask.nii.gz")
        # Verify that saving retained the source grid, label values, and digest.
        saved = read_image(stage / "mask.nii.gz", kind="label")
        assert_same_grid(edited, saved)
        if volume_digest(saved) != report["mask_volume_sha256"]:
            raise ValueError("Saved edit differs from the computed mask.")
        write_json(stage / "label.json", dictionary)
        write_json(stage / "quality.json", quality)
        report["file_sha256"] = {name: sha256_file(stage / name) for name in report["files"] if name != "run.json"}
        write_json(stage / "run.json", report)
        # Reserve the destination exclusively; run.json is published last and is
        # the success marker. A failed write removes only files created here.
        output.mkdir(exist_ok=False)
        published = []
        try:
            for name in report["files"]:
                destination = output / name
                with destination.open("xb") as stream:
                    published.append(destination)
                    stream.write((stage / name).read_bytes())
        except Exception:
            for path in published:
                path.unlink(missing_ok=True)
            output.rmdir()
            raise
    return report
