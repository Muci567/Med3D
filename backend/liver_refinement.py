"""Truth-free mask operations and preregistered development/confirmation decisions."""
import numpy as np
from scipy import ndimage
from backend.algorithms.volume import ImageVolume, assert_same_grid


def threshold_foreground(probabilities, threshold):
    """Threshold native-space binary-class probabilities, retaining background ties."""
    probabilities = np.asarray(probabilities)
    if (probabilities.ndim != 4 or probabilities.shape[0] != 2
            or not np.isfinite(probabilities).all()
            or np.any(probabilities < 0) or np.any(probabilities > 1)
            or not np.isfinite(threshold) or not 0 < threshold < 1):
        raise ValueError("Expected finite two-class 3D probabilities and a threshold inside (0,1).")
    return (probabilities[1] > threshold).astype(np.uint8)


def physical_mask_boundary(prediction, spacing, *, operation, radius_mm=1):
    """Bounded native-grid morphology with millimetre radii; no component deletion."""
    prediction = np.asarray(prediction, bool)
    spacing = np.asarray(spacing, float)
    if (prediction.ndim != 3 or spacing.shape != (3,) or not np.isfinite(spacing).all()
            or np.any(spacing <= 0) or not np.isfinite(radius_mm) or not 0 < radius_mm <= 5):
        raise ValueError("Expected 3D mask, positive spacing and a bounded physical radius.")
    if operation == "fill-holes":
        return ndimage.binary_fill_holes(prediction)
    if operation not in {"dilate", "close"}:
        raise ValueError("Unknown boundary operation.")
    extent = np.ceil(radius_mm / spacing).astype(int)
    coordinates = np.ogrid[tuple(slice(-int(n), int(n)+1) for n in extent)]
    distance2 = sum((axis * step) ** 2 for axis, step in zip(coordinates, spacing))
    structure = distance2 <= radius_mm ** 2 + 1e-12
    if operation == "dilate":
        return ndimage.binary_dilation(prediction, structure=structure)
    # Padding avoids deleting original foreground touching a volume boundary.
    padded = np.pad(prediction, [(int(n), int(n)) for n in extent])
    result = ndimage.binary_closing(padded, structure=structure)
    slices = tuple(slice(int(n), int(n)+size) for n, size in zip(extent, prediction.shape))
    return result[slices] | prediction


def retain_confident_components(probabilities, threshold, minimum_mean):
    """Retain whole predicted components by mean model confidence, never by size."""
    mask = threshold_foreground(probabilities, threshold).astype(bool)
    if not np.isfinite(minimum_mean) or not 0 <= minimum_mean <= 1:
        raise ValueError("Component mean confidence must be inside [0,1].")
    labels, count = ndimage.label(mask, ndimage.generate_binary_structure(3, 3))
    sizes = np.bincount(labels.ravel(), minlength=count+1)
    totals = np.bincount(labels.ravel(), weights=probabilities[1].ravel(), minlength=count+1)
    means = np.divide(totals, sizes, out=np.zeros_like(totals), where=sizes > 0)
    keep = means >= minimum_mean
    keep[0] = False
    return keep[labels].astype(np.uint8)


def crop_to_ai_liver(image, liver, *, margin_mm=20):
    assert_same_grid(image, liver)
    if not np.isfinite(margin_mm) or margin_mm < 0 or not np.any(liver.data == 1):
        raise ValueError("Expected nonempty AI liver and a finite nonnegative crop margin.")
    bounds = ndimage.find_objects((liver.data == 1).astype(np.uint8))[0]
    padding = np.ceil(margin_mm / np.asarray(image.spacing)).astype(int)
    starts = np.asarray([max(0, b.start - int(p)) for b, p in zip(bounds, padding)])
    stops = np.asarray([min(n, b.stop + int(p)) for n, b, p in zip(image.data.shape, bounds, padding)])
    slices = tuple(slice(int(a), int(b)) for a, b in zip(starts, stops))
    affine = image.affine.copy()
    affine[:3, 3] += affine[:3, :3] @ starts
    return ImageVolume(image.data[slices], affine, image.modality, image.intensity_unit, image.kind), slices


def constrain_to_liver(prediction, liver, spacing, *, margin_mm=3):
    prediction, liver = np.asarray(prediction, bool), np.asarray(liver, bool)
    spacing = np.asarray(spacing, float)
    if (prediction.ndim != 3 or prediction.shape != liver.shape or spacing.shape != (3,)
            or not np.isfinite(spacing).all() or np.any(spacing <= 0)
            or not np.isfinite(margin_mm) or margin_mm < 0):
        raise ValueError("Expected matching 3D grids and positive millimetre spacing.")
    if not liver.any():
        raise ValueError("Predicted liver is empty; do not silently erase all lesion predictions.")
    allowed = liver if margin_mm == 0 else ndimage.distance_transform_edt(~liver, sampling=spacing) <= margin_mm
    return prediction & allowed


def retain_liver_components(prediction, liver, spacing, *, margin_mm=0):
    """Keep whole touching components, including their parts outside the liver."""
    prediction = np.asarray(prediction, bool)
    allowed = constrain_to_liver(np.ones_like(prediction), liver, spacing, margin_mm=margin_mm)
    labels, count = ndimage.label(prediction, structure=ndimage.generate_binary_structure(3, 3))
    keep = np.zeros(count + 1, bool)
    keep[np.unique(labels[prediction & allowed])] = True
    keep[0] = False
    return keep[labels]


def paired_scores(baseline, candidate, patients):
    def index(report):
        rows = {r["case_id"]: r for r in report["rows"]}
        if len(rows) != len(report["rows"]) or set(rows) != set(patients):
            raise ValueError("Every planned patient must occur exactly once.")
        return rows
    before, after = index(baseline), index(candidate)
    pairs = []
    for patient in patients:
        a, b = before[patient], after[patient]
        valid = True
        for row in (a, b):
            m = row.get("metrics") or {}
            valid &= (row["status"] in {"ok", "one_empty"} and m.get("prediction_labels") == [1]
                      and m.get("truth_labels") == [2] and m.get("dice") is not None
                      and np.isfinite(m["dice"]) and 0 <= m["dice"] <= 1)
        for field in ("image", "truth"):
            hashes = [row.get("input_sha256", {}).get(field) for row in (a, b)]
            if all(hashes) and hashes[0] != hashes[1]:
                raise ValueError("Paired input hashes differ.")
            valid &= bool(all(hashes))
        pairs.append({"case_id": patient, "valid": bool(valid),
                      "baseline": a.get("metrics"), "candidate": b.get("metrics"),
                      "dice_delta": b["metrics"]["dice"] - a["metrics"]["dice"] if valid else None,
                      "errors": [r.get("error") for r in (a, b) if r.get("error")]})
    complete = all(p["valid"] for p in pairs)
    return {"complete": complete, "pairs": pairs,
            "distance_worsened": {metric: [p["case_id"] for p in pairs if p["valid"]
                and p["baseline"].get(metric) is not None and p["candidate"].get(metric) is not None
                and p["candidate"][metric] > p["baseline"][metric]] for metric in ("assd_mm", "hd95_mm")},
            "mean_delta": float(np.mean([p["dice_delta"] for p in pairs])) if complete else None,
            "worst_dice": min(p["candidate"]["dice"] for p in pairs) if complete else None,
            "candidate_mean": float(np.mean([p["candidate"]["dice"] for p in pairs])) if complete else None}


def choose_development(comparisons):
    eligible = [name for name, c in comparisons.items() if c["complete"] and c["mean_delta"] >= .02
                and all(p["dice_delta"] >= 0 for p in c["pairs"])]
    return min(eligible, key=lambda name: (-comparisons[name]["worst_dice"],
                                         -comparisons[name]["candidate_mean"], name)) if eligible else None


def accept_confirmation(comparison):
    return bool(comparison["complete"] and len(comparison["pairs"]) == 8
                and comparison["mean_delta"] >= .02
                and sum(p["dice_delta"] >= -1e-6 for p in comparison["pairs"]) >= 6
                and all(p["dice_delta"] >= -.10 for p in comparison["pairs"]))
