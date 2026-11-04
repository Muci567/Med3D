"""Serializable measurement annotations for the platform layer."""
import json
from pathlib import Path
import numpy as np


def make_annotation(kind, points, *, label=None, annotation_id=None):
    if kind not in {"point", "line", "plane", "angle"}:
        raise ValueError("kind must be point, line, plane or angle")
    values = np.asarray(points, dtype=float)
    required = {"point": 1, "line": 2, "plane": 3, "angle": 3}[kind]
    if values.shape != (required, 3) or not np.isfinite(values).all():
        raise ValueError(f"{kind} requires {required} finite RAS/mm points")
    return {"id": annotation_id, "kind": kind, "label": label, "unit": "mm",
            "coordinate_system": "RAS", "points_ras_mm": values.tolist()}


def save_annotations(annotations, path):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(list(annotations), ensure_ascii=False, indent=2), encoding="utf-8")
    return path