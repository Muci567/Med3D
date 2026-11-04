import numpy as np
from scipy import ndimage
from skimage.measure import label as connected_labels

from backend.algorithms.volume import ImageVolume, assert_same_grid


def separate_components(volume, *, organ_type, label_ids=None, keep_components=None,
                        min_volume_mm3=0):
    """Separate foreground components; organ presets are not anatomical recognition."""
    presets = {"lung_lobes": 5, "vessels": 1, "muscles": None, "ribs": 24}
    if volume.kind != "label" or organ_type not in presets:
        raise ValueError("Require a label volume and a supported organ_type")
    if not np.isfinite(min_volume_mm3) or min_volume_mm3 < 0:
        raise ValueError("Minimum volume must be finite and nonnegative")
    if keep_components is not None and (type(keep_components) is not int or keep_components < 1):
        raise ValueError("keep_components must be a positive integer")
    if label_ids is not None and (not label_ids or any(type(i) is not int or not 1 <= i <= 255 for i in label_ids)):
        raise ValueError("label_ids must contain positive integer labels")
    foreground = volume.data > 0 if label_ids is None else np.isin(volume.data, label_ids)
    components = connected_labels(foreground, connectivity=3)
    sizes = np.bincount(components.ravel())
    ids = [i for i in range(1, len(sizes)) if sizes[i] * volume.voxel_volume_mm3 >= min_volume_mm3]
    ids.sort(key=lambda i: (-int(sizes[i]), i))
    limit = keep_components if keep_components is not None else presets[organ_type]
    if limit is not None:
        ids = ids[:limit]
    if not ids:
        raise ValueError("连通域筛选结果为空，请检查前景标签和最小体积")
    if len(ids) > 255:
        raise ValueError("连通域超过 255 个，请设置 keep_components 或增大 min_volume_mm3")
    mapping = np.zeros(len(sizes), dtype=np.uint8)
    mapping[ids] = np.arange(1, len(ids) + 1, dtype=np.uint8)
    operation = {"op": "separate_components", "params": {
        "organ_type": organ_type, "label_ids": label_ids, "keep_components": limit,
        "min_volume_mm3": min_volume_mm3, "connectivity": 26},
        "warning": "仅按连通域体积排序筛选；器官类型只是数量预设，不识别解剖组织，不能将相连肺叶自动分开"}
    return ImageVolume(mapping[components], volume.affine, volume.modality, "label", "label",
                       volume.history + (operation,))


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
