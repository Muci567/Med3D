import numpy as np
from scipy import ndimage

from backend.algorithms.volume import assert_same_grid


def validate_labels(labels):
    if not isinstance(labels, (list, tuple)) or not labels or any(
        type(label) is not int or not 1 <= label <= 255 for label in labels
    ) or len(set(labels)) != len(labels):
        raise ValueError("Target labels must be a nonempty list of unique integers 1..255.")
    return list(labels)


def evaluate(prediction, truth, *, label_id=1, prediction_labels=None, truth_labels=None):
    assert_same_grid(prediction, truth)
    if prediction.kind != "label" or truth.kind != "label":
        raise ValueError("Evaluation requires two label volumes.")
    if type(label_id) is not int or not 1 <= label_id <= 255:
        raise ValueError("Evaluation label must be 1..255; background is not a target.")
    pred_ids = validate_labels([label_id] if prediction_labels is None else prediction_labels)
    truth_ids = validate_labels([label_id] if truth_labels is None else truth_labels)
    a, b = np.isin(prediction.data, pred_ids), np.isin(truth.data, truth_ids)
    na, nb = int(a.sum()), int(b.sum())
    intersection = int(np.count_nonzero(a & b))
    result = {
        "label_id": label_id, "prediction_labels": pred_ids, "truth_labels": truth_ids,
        "prediction_voxels": na, "truth_voxels": nb,
        "prediction_volume_mm3": na * prediction.voxel_volume_mm3,
        "truth_volume_mm3": nb * truth.voxel_volume_mm3,
        "dice": 2 * intersection / (na + nb) if na + nb else None,
        "iou": intersection / (na + nb - intersection) if na + nb else None,
        "assd_mm": None, "hd95_mm": None,
        "status": "ok" if na and nb else "both_empty" if not na and not nb else "one_empty",
        "surface_definition": "6-neighbour boundary voxel centres; pooled directed distances",
    }
    if not na or not nb:
        return result
    # Restrict distance transforms to the union bounding box plus background.
    # This preserves distances and surfaces while avoiding full-CT float64 grids.
    union = a | b
    bounds = []
    for axis in range(3):
        occupied = np.flatnonzero(union.any(axis=tuple(i for i in range(3) if i != axis)))
        bounds.append(slice(max(0, int(occupied[0]) - 1), min(a.shape[axis], int(occupied[-1]) + 2)))
    a, b = a[tuple(bounds)], b[tuple(bounds)]
    structure = ndimage.generate_binary_structure(3, 1)
    sa = a & ~ndimage.binary_erosion(a, structure, border_value=0)
    sb = b & ~ndimage.binary_erosion(b, structure, border_value=0)
    dab = ndimage.distance_transform_edt(~sb, sampling=prediction.spacing)[sa]
    dba = ndimage.distance_transform_edt(~sa, sampling=prediction.spacing)[sb]
    distances = np.concatenate([dab, dba])
    result.update(assd_mm=float(distances.mean()), hd95_mm=float(np.percentile(distances, 95)))
    return result
