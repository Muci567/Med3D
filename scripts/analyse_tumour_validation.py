"""Describe errors without changing predictions; make native-slice comparison PNGs."""
import argparse
import json
from pathlib import Path

import numpy as np
from scipy import ndimage

from backend.algorithms.volume import assert_same_grid
from backend.io_formats.images import read_image
from backend.pipeline import write_json


def analyse(study, output):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D

    study, output = Path(study), Path(output)
    if output.exists():
        raise FileExistsError(f"Output already exists: {output}")
    report = json.loads((study / "evaluation/report.json").read_text(encoding="utf-8"))
    manifest = json.loads((study / "manifest.json").read_text(encoding="utf-8"))
    cases = {case["case_id"]: case for case in manifest["cases"]}
    output.mkdir(parents=True, exist_ok=False)
    records = []
    figure, axes = plt.subplots(len(report["rows"]), 3, figsize=(15, 5.8 * len(report["rows"])), squeeze=False)

    def show(axis, image, reference, prediction, k, title, *, truth=True, pred=True):
        axis.imshow(image[:, :, k].T, cmap="gray", vmin=-160, vmax=240, origin="lower")
        if truth and reference[:, :, k].any():
            axis.contour(reference[:, :, k].T, levels=[.5], colors=["#00e5ff"], linewidths=.8)
        if pred and prediction[:, :, k].any():
            axis.contour(prediction[:, :, k].T, levels=[.5], colors=["#ff6767"], linewidths=.8)
        axis.set_title(title, fontsize=9)
        axis.set_xticks([])
        axis.set_yticks([])

    for index, row in enumerate(report["rows"]):
        if row["status"] not in {"ok", "one_empty", "both_empty"}:
            for axis in axes[index]:
                axis.text(.1, .5, row["case_id"] + ": evaluation failed", transform=axis.transAxes)
                axis.axis("off")
            records.append({"case_id": row["case_id"], "error": row["error"]})
            continue
        case = cases[row["case_id"]]
        image = read_image(case["image"], modality="CT")
        prediction = read_image(case["prediction"], kind="label")
        annotation = read_image(case["truth"]["liver_tumor"], kind="label")
        assert_same_grid(image, prediction)
        assert_same_grid(image, annotation)
        a, b = prediction.data == 64, annotation.data == 2
        whole_liver = np.isin(annotation.data, [1, 2])
        tp, fp, fn = int((a & b).sum()), int((a & ~b).sum()), int((~a & b).sum())
        pred_components, npred = ndimage.label(a, structure=ndimage.generate_binary_structure(3, 3))
        true_components, ntruth = ndimage.label(b, structure=ndimage.generate_binary_structure(3, 3))
        missed = sum(not np.any(a[true_components == label]) for label in range(1, ntruth + 1))
        false_components = sum(not np.any(b[pred_components == label]) for label in range(1, npred + 1))
        reference_slice = int(np.argmax(b.sum(axis=(0, 1))))
        error_slice = int(np.argmax((a & ~b).sum(axis=(0, 1))))
        record = {"case_id": row["case_id"], "metrics": row["metrics"], "true_positive_voxels": tp,
                  "false_positive_voxels": fp, "false_negative_voxels": fn,
                  "voxel_recall": tp / int(b.sum()) if b.any() else None,
                  "voxel_precision": tp / int(a.sum()) if a.any() else None,
                  "predicted_voxels_outside_reference_whole_liver": int((a & ~whole_liver).sum()),
                  "predicted_components_26_neighbour": npred, "reference_components_26_neighbour": ntruth,
                  "reference_components_with_zero_overlap": missed,
                  "predicted_components_with_zero_overlap": false_components,
                  "component_definition": "26-neighbour voxel connectivity; not clinical lesion counts",
                  "preview_reference_max_area_native_slice": reference_slice,
                  "preview_false_positive_max_area_native_slice": error_slice,
                  "input_sha256": row["input_sha256"], "mask_changed": False}
        records.append(record)
        dice = row["metrics"]["dice"]
        show(axes[index, 0], image.data, b, a, reference_slice,
             f"{row['case_id']} | human tumour reference\nnative k={reference_slice}", pred=False)
        show(axes[index, 1], image.data, b, a, reference_slice,
             f"Same slice | 3D Dice={dice:.4f}" if dice is not None else "Both masks empty")
        show(axes[index, 2], image.data, b, a, error_slice,
             f"Slice with most false-positive voxels\nnative k={error_slice}")
    figure.legend(handles=[Line2D([0], [0], color="#00e5ff", label="Human tumour label 2"),
                           Line2D([0], [0], color="#ff6767", label="AI project label 64")],
                  loc="upper center", ncol=2, frameon=False)
    figure.text(.5, .015, "MSD Task03 Liver, cases fixed before inference; CC-BY-SA-4.0. Simpson et al., 2019.\n"
                "Native planes; CT window [-160, 240] HU. Descriptive two-patient validation; training overlap unknown.",
                ha="center", fontsize=8)
    figure.subplots_adjust(left=.02, right=.98, bottom=.09, top=.91, wspace=.14, hspace=.22)
    figure.savefig(output / "tumour-reference-comparison.png", dpi=150)
    plt.close(figure)
    result = {"source_study": str(study.resolve()), "prediction_labels": [64], "truth_labels": [2],
              "mask_changed": False, "cases": records,
              "interpretation": "Error analysis only; no postprocessing or model selection applied to improve these scores."}
    write_json(output / "diagnostics.json", result)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    analyse(args.study, args.output)
