import numpy as np
from scipy import ndimage

from backend.algorithms.volume import assert_same_grid


def evaluate(prediction, truth, *, label_id=1):
    assert_same_grid(prediction, truth)
    if prediction.kind != "label" or truth.kind != "label":
        raise ValueError("Evaluation requires two label volumes.")
    if not isinstance(label_id, int) or not 1 <= label_id <= 255:
        raise ValueError("Evaluation label must be 1..255; background is not a target.")
    a, b = prediction.data == label_id, truth.data == label_id
    na, nb = int(a.sum()), int(b.sum())
    intersection = int(np.count_nonzero(a & b))
    result = {
        "label_id": label_id, "prediction_voxels": na, "truth_voxels": nb,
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
    structure = ndimage.generate_binary_structure(3, 1)
    sa = a & ~ndimage.binary_erosion(a, structure, border_value=0)
    sb = b & ~ndimage.binary_erosion(b, structure, border_value=0)
    dab = ndimage.distance_transform_edt(~sb, sampling=prediction.spacing)[sa]
    dba = ndimage.distance_transform_edt(~sa, sampling=prediction.spacing)[sb]
    distances = np.concatenate([dab, dba])
    result.update(assd_mm=float(distances.mean()), hd95_mm=float(np.percentile(distances, 95)))
    return result
