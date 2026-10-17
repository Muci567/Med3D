"""Audit an existing batch report and explain its segmentation errors without modifying masks."""
import argparse
import csv
import json
from pathlib import Path

import numpy as np

from backend.algorithms.segmentation_diagnostics import diagnose_segmentation
from backend.algorithms.volume import assert_same_grid
from backend.io_formats.images import read_image
from backend.model_adapters import sha256_file
from backend.pipeline import git_revision, write_json


def render_preview(row, pred_ids, truth_ids, destination):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    import nibabel as nib

    # Validate in the original grid before exact axis permutations/flips for display.
    volumes = [read_image(row[field], kind="image" if field == "image" else "label")
               for field in ("image", "prediction", "truth")]
    for volume in volumes[1:]:
        assert_same_grid(volumes[0], volume)
    canonical = [nib.as_closest_canonical(nib.Nifti1Image(v.data, v.affine)) for v in volumes]
    image = np.asanyarray(canonical[0].dataobj)
    prediction = np.isin(np.asanyarray(canonical[1].dataobj), pred_ids)
    truth = np.isin(np.asanyarray(canonical[2].dataobj), truth_ids)
    fn = truth & ~prediction
    fp = prediction & ~truth
    coords = np.nonzero(prediction | truth)
    if not len(coords[0]):
        return False
    spacing = canonical[0].header.get_zooms()
    fig, axes = plt.subplots(3, 3, figsize=(14, 14), layout="constrained", facecolor="#111827")
    for col, (axis, name) in enumerate(((2, "Axial"), (1, "Coronal"), (0, "Sagittal"))):
        fn_profile = fn.sum(axis=tuple(i for i in range(3) if i != axis))
        fp_profile = fp.sum(axis=tuple(i for i in range(3) if i != axis))
        centre = int(np.median(coords[axis]))
        worst = int(np.argmax(fn_profile)) if fn_profile.any() else centre
        excess = int(np.argmax(fp_profile)) if fp_profile.any() else centre
        dims = [i for i in range(3) if i != axis]
        for r, (index, selection) in enumerate(((centre, "target centre"), (worst, "most missed voxels"),
                                               (excess, "most excess voxels"))):
            ax = axes[r, col]
            plane = [slice(None)] * 3
            plane[axis] = index
            plane = tuple(plane)
            ax.imshow(image[plane].T, cmap="gray", vmin=-160, vmax=240, origin="lower",
                      aspect=float(spacing[dims[1]] / spacing[dims[0]]), interpolation="nearest")
            if truth[plane].any():
                ax.contour(truth[plane].T, levels=[.5], colors=["#ff6565"], linewidths=.9)
            if prediction[plane].any():
                ax.contour(prediction[plane].T, levels=[.5], colors=["#46ebaa"], linewidths=.9)
            for d, setter in ((dims[0], ax.set_xlim), (dims[1], ax.set_ylim)):
                margin = 20 / float(spacing[d])
                setter(max(0, int(coords[d].min()) - margin), min(image.shape[d] - 1, int(coords[d].max()) + margin))
            ax.set_title(f"{name} | {selection} | RAS axis index {index}", color="white", fontsize=10)
            ax.axis("off")
    fig.suptitle(f"{row['case_id']} | human annotation vs prediction\n"
                 f"Source spacing {spacing[0]:.3f}/{spacing[1]:.3f}/{spacing[2]:.3f} mm; "
                 "RAS reorientation only, no interpolation", color="white", fontsize=13)
    fig.legend(handles=[Line2D([0], [0], color="#ff6565", label="Human liver + tumour"),
                        Line2D([0], [0], color="#46ebaa", label="Model liver")],
               loc="outside lower center", ncol=2, labelcolor="white", facecolor="#111827", edgecolor="none")
    fig.savefig(destination, dpi=140, facecolor=fig.get_facecolor())
    plt.close(fig)
    return True


def analyze(report_path, output_dir, *, previews=0, preview_cases=()):
    if type(previews) is not int or previews < 0:
        raise ValueError("previews must be a nonnegative integer.")
    output = Path(output_dir)
    if output.exists():
        raise FileExistsError("Analysis output already exists; choose a new directory.")
    report_path = Path(report_path).resolve()
    report = json.loads(report_path.read_text(encoding="utf-8"))
    if report.get("schema_version") != "1.0" or report.get("status") not in {"completed", "completed_with_errors"}:
        raise ValueError("Analysis requires a completed version 1.0 batch report.")
    if not isinstance(report.get("cases"), list) or not report["cases"]:
        raise ValueError("Source report must contain cases.")
    source_ids = [row["case_id"] for row in report["cases"]]
    if len(set(source_ids)) != len(source_ids):
        raise ValueError("Source report has duplicate case IDs.")
    if set(preview_cases) - set(source_ids):
        raise ValueError("Requested preview case is absent from the batch report.")
    if previews or preview_cases:
        try:
            import matplotlib  # noqa: F401
        except ImportError as exc:
            raise RuntimeError('Previews require python -m pip install -e ".[analysis]".') from exc
    output.mkdir(parents=True)
    result = {"schema_version": "1.0", "status": "running", "git": git_revision(),
              "source_report": str(report_path), "source_report_sha256": sha256_file(report_path),
              "source_git": report.get("git"), "dataset": report.get("dataset"),
              "prediction_labels": report["prediction_labels"], "truth_labels": report["truth_labels"],
              "interpretation": "Descriptive error analysis; no masks or model defaults changed; not an independent benchmark.",
              "cases": []}
    write_json(output / "analysis.json", result)
    for row in report["cases"]:
        entry = {"case_id": row["case_id"], "status": "source_error" if row["status"] == "error" else "error",
                 "error": row.get("error"), "diagnostics": None, "preview": None}
        if row["status"] != "error":
            try:
                for field in ("prediction", "truth"):
                    if sha256_file(row[field]) != row["input_sha256"][field]:
                        raise ValueError(f"{field} hash differs from the measured batch input.")
                entry["diagnostics"] = diagnose_segmentation(
                    read_image(row["prediction"], kind="label"), read_image(row["truth"], kind="label"),
                    prediction_labels=report["prediction_labels"], truth_labels=report["truth_labels"])
                entry["status"], entry["error"] = "ok", None
            except Exception as exc:
                entry["error"] = f"{type(exc).__name__}: {exc}"
        result["cases"].append(entry)
        write_json(output / "analysis.json", result)
    valid = [row for row in result["cases"] if row["status"] == "ok"]
    ranked = sorted(valid, key=lambda row: (row["diagnostics"]["overlap"]["dice"]
                                           if row["diagnostics"]["overlap"]["dice"] is not None else -1, row["case_id"]))
    selected = {row["case_id"] for row in ranked[:previews]} | set(preview_cases)
    source_by_id = {row["case_id"]: row for row in report["cases"]}
    for rank, row in enumerate(ranked):
        if row["case_id"] not in selected:
            continue
        try:
            source = source_by_id[row["case_id"]]
            if "image" not in source or sha256_file(source["image"]) != source["input_sha256"]["image"]:
                raise ValueError("Original CT unavailable or changed; cannot render a verified overlay.")
            destination = output / f"preview-{rank+1:02d}.png"  # No report-provided names used as file paths.
            if render_preview(source, report["prediction_labels"], report["truth_labels"], destination):
                row["preview"] = destination.name
            else:
                row["preview_note"] = "No target voxels on either side."
        except Exception as exc:
            row["preview_error"] = f"{type(exc).__name__}: {exc}"
    result["summary"] = {"total": len(result["cases"]), "analyzed": len(valid),
                         "source_errors": sum(row["status"] == "source_error" for row in result["cases"]),
                         "analysis_errors": sum(row["status"] == "error" for row in result["cases"]),
                         "preview_errors": sum("preview_error" in row for row in result["cases"]),
                         "worst_first": [row["case_id"] for row in ranked]}
    result["status"] = "completed_with_errors" if any(result["summary"][key] for key in
                                                      ("source_errors", "analysis_errors", "preview_errors")) else "completed"
    write_json(output / "analysis.json", result)
    with (output / "diagnostics.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        fields = ["case_id", "status", "dice", "precision", "recall", "false_negative_ml", "false_positive_ml",
                  "relative_volume_error", "components", "boundary_faces", "largest_dice", "filled_dice", "error"]
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for row in result["cases"]:
            flat = {"case_id": row["case_id"], "status": row["status"], "error": row["error"]}
            if row["diagnostics"] is not None:
                diagnostics = row["diagnostics"]
                flat.update({k: v for k, v in diagnostics["overlap"].items() if k in fields})
                flat.update(components=diagnostics["prediction_quality"]["component_count"],
                            boundary_faces=";".join(diagnostics["truth_quality"]["boundary_faces"]),
                            largest_dice=diagnostics["postprocessing_counterfactuals"]["keep_largest"]["dice"],
                            filled_dice=diagnostics["postprocessing_counterfactuals"]["fill_holes"]["dice"])
            writer.writerow(flat)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--previews", type=int, default=0, help="Preview the N lowest-Dice cases (requires analysis extra)")
    parser.add_argument("--preview-case", action="append", default=[], help="Also preview a named case")
    args = parser.parse_args()
    analysis = analyze(args.report, args.output, previews=args.previews, preview_cases=args.preview_case)
    print(json.dumps({"status": analysis["status"], "summary": analysis["summary"]}, indent=2))
    raise SystemExit(0 if analysis["status"] == "completed" else 2)
