import argparse
import json
from pathlib import Path
import sys

from backend.algorithms.metrics import evaluate
from backend.algorithms import preprocess
from backend.algorithms.registration import register_rigid
from backend.batch import run_batch
from backend.cohort import run_cohort
from backend.ai_catalog import target_catalog
from backend.centerline import run_centerline
from backend.io_formats.dicom import list_dicom_series
from backend.io_formats.images import read_image, write_image
from backend.mask_edit import run_mask_edit, validate_mask_edit
from backend.model_adapters import AI_TARGETS
from backend.pipeline import run_segmentation, write_json
from backend.specialty import TASK_MODELS, run_specialty, specialty_catalog


def build_parser():
    parser = argparse.ArgumentParser(description="Med3D imaging and segmentation (RAS mm, xyz arrays)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("targets", help="List stable CT AI labels and unavailable capabilities")
    sub.add_parser("specialty-targets", help="List task-specific CT nerve/cartilage/liver-tumour models")
    cohort = sub.add_parser("cohort-evaluate", help="Evaluate a human-labelled multi-tissue manifest (schema 2.0)")
    cohort.add_argument("manifest", type=Path)
    cohort.add_argument("--output", type=Path, required=True)
    specialty = sub.add_parser("specialty-segment", help="Run a named specialty CT model on its native grid")
    specialty.add_argument("input", type=Path)
    specialty.add_argument("--output", type=Path, required=True)
    specialty.add_argument("--task", choices=list(TASK_MODELS), required=True)
    specialty.add_argument("--targets", nargs="+")
    specialty.add_argument("--modality", choices=["CT", "MR", "UNKNOWN"], default="CT")
    specialty.add_argument("--model-cache", type=Path, default=Path("models/totalsegmentator"))
    specialty.add_argument("--device", choices=["cpu", "gpu", "mps"], default="cpu")
    center = sub.add_parser("centerline", help="Seed-assisted paths inside a selected tubular mask (RAS mm)")
    center.add_argument("mask", type=Path)
    center.add_argument("--output", type=Path, required=True)
    center.add_argument("--label-id", type=int, required=True)
    center.add_argument("--start-ras", type=float, nargs=3, required=True)
    center.add_argument("--end-ras", type=float, nargs=3, action="append", required=True)
    center.add_argument("--center-weight", type=float, default=2.)
    center.add_argument("--max-nodes", type=int, default=200000)
    validate = sub.add_parser("validate-edits", help="Dry-run all edits without publishing a new version")
    validate.add_argument("parent_run", type=Path)
    validate.add_argument("--operations", type=Path, required=True)
    validate.add_argument("--label-dictionary", type=Path)
    series = sub.add_parser("series", help="List DICOM series without exporting patient identifiers")
    series.add_argument("directory", type=Path)
    inspect = sub.add_parser("inspect", help="Inspect volume spatial metadata")
    inspect.add_argument("input", type=Path)
    inspect.add_argument("--modality", choices=["CT", "MR", "UNKNOWN"], default="UNKNOWN")
    inspect.add_argument("--series-uid")
    registration = sub.add_parser("register-rigid", help="Rigidly align a moving image to a reference grid (RAS/mm)")
    registration.add_argument("reference", type=Path)
    registration.add_argument("moving", type=Path)
    registration.add_argument("--output", type=Path, required=True, help="New directory; existing runs are never overwritten")
    registration.add_argument("--reference-modality", choices=["CT", "MR", "UNKNOWN"], default="UNKNOWN")
    registration.add_argument("--moving-modality", choices=["CT", "MR", "UNKNOWN"], default="UNKNOWN")
    registration.add_argument("--reference-series-uid")
    registration.add_argument("--moving-series-uid")
    registration.add_argument("--max-iterations", type=int, default=100)
    registration.add_argument("--sampling-percentage", type=float, default=0.2)
    registration.add_argument("--seed", type=int, default=17)
    segment = sub.add_parser("segment", help="Segment and export a mask on the original input grid")
    segment.add_argument("input", type=Path)
    segment.add_argument("--output", type=Path, required=True, help="New directory; existing runs are never overwritten")
    segment.add_argument("--method", choices=["threshold", "region-grow", "liver-ai", "organs-ai"], default="threshold")
    segment.add_argument("--ai-targets", nargs="+", choices=list(AI_TARGETS), help="organs-ai only; default both kidneys")
    segment.add_argument("--modality", choices=["CT", "MR", "UNKNOWN"], default="UNKNOWN")
    segment.add_argument("--series-uid")
    segment.add_argument("--lower", type=float)
    segment.add_argument("--upper", type=float)
    segment.add_argument("--seed-ras", type=float, nargs=3, action="append", default=[], metavar=("R", "A", "S"))
    segment.add_argument("--label-id", type=int, default=1)
    segment.add_argument("--label-name", default="target")
    segment.add_argument("--roi", type=Path)
    segment.add_argument("--spacing", nargs=3, type=float, metavar=("X", "Y", "Z"))
    segment.add_argument("--orient-ras", action="store_true")
    segment.add_argument("--denoise", choices=["gaussian", "median"])
    segment.add_argument("--keep-components", type=int, help="Default: retain all components")
    segment.add_argument("--fill-holes", action="store_true")
    segment.add_argument("--min-volume-mm3", type=float, default=0)
    segment.add_argument("--max-volume-mm3", type=float)
    segment.add_argument("--model-cache", type=Path, default=Path("models/totalsegmentator"))
    segment.add_argument("--device", choices=["cpu", "gpu", "mps"], default="cpu")
    segment.add_argument("--full-resolution", action="store_true", help="AI: use 1.5mm instead of fast 3mm model")
    edit = sub.add_parser("edit-mask", help="Save manual edits or a restore as a new mask version")
    edit.add_argument("parent_run", type=Path, help="Successful run containing mask.nii.gz, label.json, run.json")
    edit.add_argument("--output", type=Path, required=True, help="New run directory; never overwrites existing masks")
    action = edit.add_mutually_exclusive_group(required=True)
    action.add_argument("--operations", type=Path, help="JSON array of RAS-mm brush/erase/fill/polygon operations")
    action.add_argument("--restore-run", type=Path, help="Earlier run on the same source/version root")
    edit.add_argument("--label-dictionary", type=Path, help="Complete label.json including new labels, if any")
    prep = sub.add_parser("preprocess", help="Orient/resample/denoise/normalize an image")
    prep.add_argument("input", type=Path)
    prep.add_argument("--output", type=Path, required=True, help="New directory")
    prep.add_argument("--modality", choices=["CT", "MR", "UNKNOWN"], default="UNKNOWN")
    prep.add_argument("--series-uid")
    prep.add_argument("--spacing", type=float, nargs=3)
    prep.add_argument("--orient-ras", action="store_true")
    prep.add_argument("--denoise", choices=["gaussian", "median"])
    prep.add_argument("--normalize", choices=["window", "zscore"])
    prep.add_argument("--window", type=float, nargs=2, default=[-160, 240])
    metrics = sub.add_parser("evaluate", help="Compare aligned labelmaps (no implicit registration)")
    metrics.add_argument("prediction", type=Path)
    metrics.add_argument("truth", type=Path)
    metrics.add_argument("--label-id", type=int, default=1)
    metrics.add_argument("--prediction-labels", type=int, nargs="+", help="Union of target labels in prediction")
    metrics.add_argument("--truth-labels", type=int, nargs="+", help="Union of target labels in human annotation")
    batch = sub.add_parser("batch-evaluate", help="Evaluate a case manifest and write JSON/CSV reports")
    batch.add_argument("manifest", type=Path)
    batch.add_argument("--output", type=Path, required=True, help="New directory")
    batch.add_argument("--infer-liver", action="store_true", help="Run CT liver AI before evaluation")
    batch.add_argument("--model-cache", type=Path, default=Path("models/totalsegmentator"))
    batch.add_argument("--device", choices=["cpu", "gpu", "mps"], default="cpu")
    batch.add_argument("--full-resolution", action="store_true")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "targets":
            result = target_catalog()
        elif args.command == "specialty-targets":
            result = specialty_catalog()
        elif args.command == "cohort-evaluate":
            report = run_cohort(args.manifest, args.output)
            result = {"status": report["status"], "output": str(args.output),
                      "summary_by_target": report["summary_by_target"], "independence": report["independence"]}
            print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
            return 0 if report["status"] == "completed" else 2
        elif args.command == "specialty-segment":
            report = run_specialty(args.input, args.output, task=args.task, targets=args.targets,
                                   modality=args.modality, model_cache=args.model_cache, device=args.device)
            result = {"status": report["status"], "output": str(args.output), "targets": report["targets"],
                      "empty_result": report["empty_result"]}
        elif args.command == "centerline":
            report = run_centerline(args.mask, args.output, label_id=args.label_id,
                                    start_ras_mm=args.start_ras, ends_ras_mm=args.end_ras,
                                    center_weight=args.center_weight, max_nodes=args.max_nodes)
            result = {"status": report["status"], "output": str(args.output), "paths": report["paths"],
                      "total_length_mm": report["total_length_mm"], "limitations": report["limitations"]}
        elif args.command == "validate-edits":
            result = validate_mask_edit(args.parent_run,
                                        json.loads(args.operations.read_text(encoding="utf-8-sig")),
                                        label_dictionary=json.loads(args.label_dictionary.read_text(encoding="utf-8-sig"))
                                        if args.label_dictionary else None)
        elif args.command == "series":
            if not args.directory.is_dir():
                raise ValueError("DICOM input must be a directory.")
            result = list_dicom_series(args.directory)
        elif args.command == "inspect":
            result = read_image(args.input, modality=args.modality, series_uid=args.series_uid).metadata()
        elif args.command == "register-rigid":
            if args.output.exists():
                raise FileExistsError("Output directory already exists; choose a new registration directory.")
            reference = read_image(args.reference, modality=args.reference_modality,
                                   series_uid=args.reference_series_uid)
            moving = read_image(args.moving, modality=args.moving_modality,
                                series_uid=args.moving_series_uid)
            registration_result = register_rigid(
                reference, moving, max_iterations=args.max_iterations,
                sampling_percentage=args.sampling_percentage, seed=args.seed,
            )
            args.output.mkdir(parents=True, exist_ok=False)
            write_image(registration_result.moving_resampled, args.output / "moving_resampled.nii.gz")
            write_json(args.output / "registration.json", registration_result.manifest())
            result = {"status": "success", "output": str(args.output),
                      "transform_type": registration_result.transform_type,
                      "metric_before": registration_result.metric_before,
                      "metric_after": registration_result.metric_after,
                      "files": ["moving_resampled.nii.gz", "registration.json"]}
        elif args.command == "segment":
            report = run_segmentation(
                args.input, args.output, modality=args.modality, method=args.method,
                lower=args.lower, upper=args.upper, seeds_ras_mm=args.seed_ras,
                label_id=args.label_id, label_name=args.label_name, spacing=args.spacing,
                orient=args.orient_ras, denoise=args.denoise, keep_components=args.keep_components,
                fill_holes=args.fill_holes, min_volume_mm3=args.min_volume_mm3,
                max_volume_mm3=args.max_volume_mm3, series_uid=args.series_uid, roi_path=args.roi,
                model_cache=args.model_cache, device=args.device, fast=not args.full_resolution,
                ai_targets=args.ai_targets,
            )
            result = {"status": report["status"], "output": str(args.output), "target": report["target"], "targets": report["targets"]}
        elif args.command == "edit-mask":
            report = run_mask_edit(
                args.parent_run, args.output,
                operations=json.loads(args.operations.read_text(encoding="utf-8-sig")) if args.operations else None,
                restore_run_dir=args.restore_run,
                label_dictionary=json.loads(args.label_dictionary.read_text(encoding="utf-8-sig")) if args.label_dictionary else None,
            )
            result = {"status": report["status"], "output": str(args.output), "run_id": report["run_id"],
                      "targets": report["targets"], "changed_voxels": report["changed_voxels"],
                      "lineage": report["lineage"]}
        elif args.command == "preprocess":
            if args.output.exists():
                raise FileExistsError("Output directory already exists; choose a new run directory.")
            volume = read_image(args.input, modality=args.modality, series_uid=args.series_uid)
            if args.orient_ras:
                volume = preprocess.orient_ras(volume)
            if args.spacing is not None:
                volume = preprocess.resample_spacing(volume, args.spacing)
            if args.denoise:
                volume = preprocess.denoise(volume, method=args.denoise)
            if args.normalize:
                volume = preprocess.normalize(volume, method=args.normalize, lower=args.window[0], upper=args.window[1])
            args.output.mkdir(parents=True, exist_ok=False)
            write_image(volume, args.output / "image.nii.gz")
            write_json(args.output / "metadata.json", volume.metadata())
            result = {"output": str(args.output), **volume.metadata()}
        elif args.command == "evaluate":
            result = evaluate(read_image(args.prediction, kind="label"), read_image(args.truth, kind="label"),
                              label_id=args.label_id, prediction_labels=args.prediction_labels, truth_labels=args.truth_labels)
        elif args.command == "batch-evaluate":
            report = run_batch(args.manifest, args.output, infer_liver=args.infer_liver,
                               model_cache=args.model_cache, device=args.device, fast=not args.full_resolution)
            result = {"status": report["status"], "output": str(args.output), "summary": report["summary"]}
            print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
            return 2 if report["summary"]["counts"]["error"] else 0
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        return 0
    except (ValueError, OSError, RuntimeError, ImportError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
