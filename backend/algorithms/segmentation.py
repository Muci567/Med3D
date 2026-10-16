import numpy as np
from scipy import ndimage

from backend.algorithms.volume import ImageVolume, assert_same_grid


def _label(volume, mask, label_id, op, params):
    if not isinstance(label_id, int) or not 1 <= label_id <= 255:
        raise ValueError("label_id must be an integer from 1 to 255.")
    return ImageVolume(
        mask.astype(np.uint8) * label_id, volume.affine, volume.modality, "label", "label",
        volume.history + ({"op": op, "params": {**params, "label_id": label_id},
                           "empty_result": not bool(mask.any())},),
    )


def threshold(volume, *, lower, upper, label_id=1, roi=None):
    if volume.kind != "image" or not np.isfinite([lower, upper]).all() or lower > upper:
        raise ValueError("Threshold requires an image and finite lower <= upper.")
    mask = (volume.data >= lower) & (volume.data <= upper)
    if roi is not None:
        assert_same_grid(volume, roi)
        if roi.kind != "label" or not np.any(roi.data):
            raise ValueError("ROI must be a nonempty label volume on the same grid.")
        mask &= roi.data > 0
    return _label(volume, mask, label_id, "threshold", {"lower": lower, "upper": upper,
                  "intensity_unit": volume.intensity_unit, "roi": roi is not None})


def region_grow(volume, *, seeds_ras_mm, lower, upper, label_id=1, connectivity=1,
                exclude_seeds_ras_mm=(), max_volume_mm3=None, roi=None):
    if not seeds_ras_mm:
        raise ValueError("At least one foreground seed is required (RAS mm).")
    if connectivity not in (1, 2, 3):
        raise ValueError("Connectivity must be 1, 2 or 3 (6,18,26 neighbours).")
    candidate = threshold(volume, lower=lower, upper=upper, roi=roi).data > 0
    components, _ = ndimage.label(candidate, ndimage.generate_binary_structure(3, connectivity))

    def component(point):
        continuous = volume.world_to_index(point)
        if np.any(continuous < -0.5) or np.any(continuous >= np.asarray(volume.data.shape) - 0.5):
            raise ValueError("Seed is outside the image grid.")
        index = np.floor(continuous + 0.5).astype(int)
        value = int(components[tuple(index)])
        if value == 0:
            raise ValueError("Seed is outside the selected intensity range or ROI.")
        return value

    included = {component(p) for p in seeds_ras_mm}
    excluded = {component(p) for p in exclude_seeds_ras_mm}
    if included & excluded:
        raise ValueError("Foreground and exclusion seeds belong to the same connected region; tighten ROI/range.")
    mask = np.isin(components, list(included - excluded))
    if max_volume_mm3 is not None:
        if not np.isfinite(max_volume_mm3) or max_volume_mm3 <= 0:
            raise ValueError("Maximum volume must be finite and positive.")
        if mask.sum() * volume.voxel_volume_mm3 > max_volume_mm3:
            raise ValueError("Grown region exceeds maximum volume; tighten ROI/intensity range.")
    return _label(volume, mask, label_id, "region_grow", {
        "seeds_ras_mm": list(seeds_ras_mm), "exclude_seeds_ras_mm": list(exclude_seeds_ras_mm),
        "lower": lower, "upper": upper, "connectivity": connectivity,
        "max_volume_mm3": max_volume_mm3, "intensity_unit": volume.intensity_unit,
    })


def postprocess(labels, *, label_id=1, keep_components=None, fill_holes=False, min_volume_mm3=0):
    if labels.kind != "label":
        raise ValueError("Postprocessing requires a label volume.")
    if not isinstance(label_id, int) or not 1 <= label_id <= 255:
        raise ValueError("label_id must be an integer from 1 to 255.")
    if keep_components is not None and (not isinstance(keep_components, int) or keep_components < 1):
        raise ValueError("keep_components must be a positive integer or None to retain all.")
    if not np.isfinite(min_volume_mm3) or min_volume_mm3 < 0:
        raise ValueError("Minimum volume must be finite and nonnegative.")
    components, n = ndimage.label(labels.data == label_id)
    sizes = np.bincount(components.ravel(), minlength=n + 1)
    ids = [i for i in range(1, n + 1) if sizes[i] * labels.voxel_volume_mm3 >= min_volume_mm3]
    ids.sort(key=lambda i: (-sizes[i], i))
    if keep_components is not None:
        ids = ids[:keep_components]
    mask = np.isin(components, ids)
    if fill_holes:
        mask = ndimage.binary_fill_holes(mask)
    output = labels.data.copy()
    output[output == label_id] = 0
    # Never overwrite other tissues while filling holes.
    output[mask & (output == 0)] = label_id
    return ImageVolume(output, labels.affine, labels.modality, "label", "label", labels.history + ({
        "op": "postprocess", "params": {"label_id": label_id, "keep_components": keep_components,
        "fill_holes": fill_holes, "min_volume_mm3": min_volume_mm3},
    },))
