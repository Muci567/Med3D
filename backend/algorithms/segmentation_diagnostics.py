"""Explain segmentation errors without changing predictions or selecting a new model."""
import numpy as np
from scipy import ndimage

from backend.algorithms.metrics import validate_labels
from backend.algorithms.volume import assert_same_grid


def _crop(mask):
    if not mask.any():
        return mask[:1, :1, :1]
    bounds = []
    for axis in range(3):
        indices = np.flatnonzero(mask.any(axis=tuple(i for i in range(3) if i != axis)))
        bounds.append(slice(int(indices[0]), int(indices[-1]) + 1))
    return mask[tuple(bounds)]


def _components(mask):
    components, count = ndimage.label(mask)  # 6-neighbour connectivity.
    sizes = np.bincount(components.ravel(), minlength=count + 1)
    sizes[0] = 0
    return components, count, sizes


def _border_faces(mask):
    return [f"{name}_{side}" for axis, name in enumerate("xyz") for side, index in (("min", 0), ("max", -1))
            if np.take(mask, index, axis=axis).any()]


def mask_quality(volume, *, label_ids=(1,)):
    """Prediction-only measurements for later platform integration; no clinical cutoffs."""
    if volume.kind != "label":
        raise ValueError("Mask quality requires a label volume.")
    ids = validate_labels(label_ids)
    mask = np.isin(volume.data, ids)
    voxels = int(mask.sum())
    components, count, sizes = _components(_crop(mask))
    largest = int(sizes.max())
    faces = _border_faces(mask)
    flags = []
    if not voxels:
        flags.append("empty_target")
    if count > 1:
        flags.append("multiple_components")
    if faces:
        flags.append("touches_image_boundary")
    return {
        "labels": ids, "voxel_count": voxels, "volume_ml": voxels * volume.voxel_volume_mm3 / 1000,
        "component_connectivity": 6, "component_count": count,
        "largest_component_fraction": largest / voxels if voxels else None,
        "outside_largest_component_ml": (voxels - largest) * volume.voxel_volume_mm3 / 1000,
        "boundary_faces": faces, "review_flags": flags,
        "interpretation": "Review prompts only; touching a boundary or multiple components may be valid anatomy/coverage.",
    }


def component_inventory(volume, *, label_id=1, limit=30):
    """Reproducible foreground seeds and sizes; never delete disconnected bones."""
    validate_labels([label_id])
    if volume.kind != "label" or type(limit) is not int or limit < 1:
        raise ValueError("Component inventory requires labels and a positive integer limit.")
    components, count, sizes = _components(volume.data == label_id)
    order = sorted(range(1, count + 1), key=lambda key: (-sizes[key], key))
    boxes = ndimage.find_objects(components)
    rows = []
    for component_id in order[:limit]:
        box = boxes[component_id - 1]
        local = components[box] == component_id
        distance = ndimage.distance_transform_edt(np.pad(local, 1), sampling=volume.spacing)[1:-1, 1:-1, 1:-1]
        index = np.array(np.unravel_index(int(np.argmax(distance)), local.shape)) + [part.start for part in box]
        rows.append({"component_id": int(component_id), "voxel_count": int(sizes[component_id]),
                     "volume_mm3": float(sizes[component_id] * volume.voxel_volume_mm3),
                     "index_bounds": [[part.start, part.stop] for part in box],
                     "seed_index_xyz": index.tolist(), "seed_ras_mm": volume.index_to_world(index).tolist()})
    return {"label_id": label_id, "connectivity": 6, "component_count": count,
            "listed_components": rows, "omitted_components": max(0, count - limit),
            "interpretation": "Foreground seed suggestions only; components have no inferred anatomical identity."}


def voxel_topology_review(volume, *, label_id=1, limit=20):
    """Locate alternating 2x2 faces that create ambiguous diagonal contacts.

    This is a voxel review, not a substitute for member 2's mesh quality checks.
    A nonzero count is not proof of a nonmanifold output for every extractor.
    """
    validate_labels([label_id])
    if volume.kind != "label" or type(limit) is not int or limit < 1:
        raise ValueError("Topology review requires labels and a positive integer limit.")
    mask = volume.data == label_id
    counts, examples = {}, []
    for p, q in ((0, 1), (0, 2), (1, 2)):
        arrays = []
        for high_p, high_q in ((False, False), (True, False), (False, True), (True, True)):
            bounds = [slice(None)] * 3
            bounds[p] = slice(1, None) if high_p else slice(None, -1)
            bounds[q] = slice(1, None) if high_q else slice(None, -1)
            arrays.append(mask[tuple(bounds)])
        a, b, c, d = arrays
        ambiguous = (a & d & ~b & ~c) | (~a & ~d & b & c)
        counts["xyz"[p] + "xyz"[q]] = int(np.count_nonzero(ambiguous))
        if len(examples) < limit:
            for index in np.argwhere(ambiguous)[:limit - len(examples)]:
                center = index.astype(float)
                center[[p, q]] += .5
                examples.append({"plane_axes": [p, q], "face_center_index_xyz": center.tolist(),
                                 "face_center_ras_mm": volume.index_to_world(center).tolist()})
    _, count26 = ndimage.label(mask, ndimage.generate_binary_structure(3, 3))
    return {"label_id": label_id, "alternating_face_counts": counts,
            "alternating_faces_total": sum(counts.values()), "examples": examples,
            "component_count_26": int(count26),
            "interpretation": "Diagonal-contact review prompts; no mask edits or mesh quality certification."}


def _dice(tp, fp, fn):
    denominator = 2 * tp + fp + fn
    return 2 * tp / denominator if denominator else None


def diagnose_segmentation(prediction, truth, *, prediction_labels=(1,), truth_labels=(1,)):
    assert_same_grid(prediction, truth)
    if prediction.kind != "label" or truth.kind != "label":
        raise ValueError("Diagnostics require two label volumes.")
    pred_ids, truth_ids = validate_labels(prediction_labels), validate_labels(truth_labels)
    a, b = np.isin(prediction.data, pred_ids), np.isin(truth.data, truth_ids)
    tp = int(np.count_nonzero(a & b))
    fp = int(np.count_nonzero(a & ~b))
    fn = int(np.count_nonzero(~a & b))
    voxel_ml = prediction.voxel_volume_mm3 / 1000
    result = {
        "prediction_quality": mask_quality(prediction, label_ids=pred_ids),
        "truth_quality": mask_quality(truth, label_ids=truth_ids),
        "overlap": {"tp_voxels": tp, "fp_voxels": fp, "fn_voxels": fn,
                    "false_positive_ml": fp * voxel_ml, "false_negative_ml": fn * voxel_ml,
                    "precision": tp / (tp + fp) if tp + fp else None,
                    "recall": tp / (tp + fn) if tp + fn else None,
                    "dice": _dice(tp, fp, fn),
                    "relative_volume_error": (fp - fn) / (tp + fn) if tp + fn else None},
        "reference_label_coverage": {}, "slice_profiles": {}, "worst_fn_slices": {},
    }
    for label_id in truth_ids:
        region = truth.data == label_id
        count = int(region.sum())
        covered = int(np.count_nonzero(a & region))
        result["reference_label_coverage"][str(label_id)] = {
            "voxel_count": count, "covered_voxels": covered,
            "coverage_fraction": covered / count if count else None,
            "missed_ml": (count - covered) * voxel_ml,
            "note": "Organ prediction coverage of this reference label; not tumour segmentation accuracy.",
        }
    for axis, name in enumerate("xyz"):
        reduce_axes = tuple(i for i in range(3) if i != axis)
        counts_a, counts_b = a.sum(axis=reduce_axes), b.sum(axis=reduce_axes)
        intersections = (a & b).sum(axis=reduce_axes)
        profile = []
        for index, (na, nb, intersection) in enumerate(zip(counts_a, counts_b, intersections)):
            if not na and not nb:
                continue
            profile.append({
                "index": index, "prediction_voxels": int(na), "truth_voxels": int(nb),
                "dice": float(2 * intersection / (na + nb)),
                "false_negative_ml": float(nb - intersection) * voxel_ml,
                "false_positive_ml": float(na - intersection) * voxel_ml,
            })
        result["slice_profiles"][name] = profile
        result["worst_fn_slices"][name] = sorted(
            [row for row in profile if row["false_negative_ml"] > 0],
            key=lambda row: (-row["false_negative_ml"], row["index"]),
        )[:3]
    # Counterfactuals quantify existing postprocessing options; they never overwrite the input.
    components, count, sizes = _components(a)
    largest = components == int(np.argmax(sizes)) if count else np.zeros_like(a)
    kept_tp, kept_fp = int(np.count_nonzero(largest & b)), int(np.count_nonzero(largest & ~b))
    del components
    # Pad the foreground bounding box to keep outside background explicit at image boundaries.
    cropped = _crop(a)
    holes = ndimage.binary_fill_holes(np.pad(cropped, 1))[1:-1, 1:-1, 1:-1] & ~cropped
    # Locate the same crop in the reference without allocating a full-size filled mask.
    bounds = []
    for axis in range(3):
        indices = np.flatnonzero(a.any(axis=tuple(i for i in range(3) if i != axis)))
        bounds.append(slice(int(indices[0]), int(indices[-1]) + 1) if len(indices) else slice(0, 1))
    recovered_tp = int(np.count_nonzero(holes & b[tuple(bounds)]))
    added_fp = int(holes.sum()) - recovered_tp
    result["postprocessing_counterfactuals"] = {
        "baseline_dice": _dice(tp, fp, fn),
        "keep_largest": {"dice": _dice(kept_tp, kept_fp, fn + tp - kept_tp),
                         "removed_tp_ml": (tp - kept_tp) * voxel_ml, "removed_fp_ml": (fp - kept_fp) * voxel_ml},
        "fill_holes": {"dice": _dice(tp + recovered_tp, fp + added_fp, fn - recovered_tp),
                       "recovered_fn_ml": recovered_tp * voxel_ml, "added_fp_ml": added_fp * voxel_ml,
                       "fraction_of_fn_recovered": recovered_tp / fn if fn else None},
        "interpretation": "Descriptive ablation on these validation cases, not a tuned or validated default policy.",
    }
    result["slice_coordinate_system"] = "native xyz array indices; affine in source grid metadata"
    result["grid"] = {"shape": list(a.shape), "spacing_mm": prediction.spacing.tolist(),
                      "affine_ras_mm": prediction.affine.tolist()}
    return result
