"""Apply an explicitly chosen recorded tumour checkpoint without any human reference input."""
import argparse
import json
import os
from pathlib import Path
import sys
import traceback

import numpy as np

from backend.algorithms.volume import ImageVolume, assert_same_grid
from backend.io_formats.images import read_image, write_image
from backend.liver_refinement import crop_to_ai_liver
from backend.model_adapters import sha256_file
from backend.pipeline import write_json
from scripts.run_liver_refinement import available_gpu
from scripts.compare_liver_models import _run_child


def predict(workspace, study, image_path, output, *, gpu=0, recorded_selection=None):
    workspace, study, output = [Path(p).resolve() for p in (workspace, study, output)]
    if os.name != "posix" or not output.is_relative_to(workspace / "results"):
        raise ValueError("Run in a new server workspace/results directory.")
    selection = recorded_selection or json.loads((study / "selected-checkpoint.json").read_text())
    checkpoint = (study / selection["checkpoint"]).resolve()
    if not checkpoint.is_relative_to(study) or sha256_file(checkpoint) != selection["checkpoint_sha256"]:
        raise ValueError("Selected checkpoint changed or points outside the recorded study.")
    output.mkdir(parents=True, exist_ok=False)
    provenance = {"algorithm": "supervised-liver-tumour-prototype", "source_study": str(study),
                  "source_study_plan_sha256": sha256_file(study / "registered-plan.json"),
                  "checkpoint_sha256": sha256_file(checkpoint), "selected_step": selection["selected_step"],
                  "input_sha256": sha256_file(image_path), "human_annotation_input": False,
                  "crop_margin_mm": 20, "production_label_64_modified": False,
                  "accuracy_for_this_patient": None, "independent_clinical_validation": False}
    provenance["selection_source"] = "explicit preregistered audit selection" if recorded_selection else "study selected-checkpoint.json"
    write_json(output / "attempt.json", provenance)
    try:
        device = available_gpu(gpu, lambda *args, **kwargs: None)
        os.environ.update(CUDA_VISIBLE_DEVICES=device["uuid"], CUDA_DEVICE_ORDER="PCI_BUS_ID", nnUNet_compile="false",
                          OMP_NUM_THREADS="4", OPENBLAS_NUM_THREADS="4", MKL_NUM_THREADS="4")
        cache = workspace / "models/totalsegmentator"
        command = [sys.executable, "-u", "-m", "scripts.run_liver_refinement", "--roi-image", str(Path(image_path).resolve()),
                   "--roi-cache", str(cache), "--roi-output", str(output / "ai-liver")]
        code = _run_child(command, Path(__file__).resolve().parents[1], dict(os.environ), output / "ai-liver.log")
        if code:
            raise RuntimeError(f"AI liver crop failed: exit {code}")
        import torch
        from nnunetv2.inference.predict_from_raw_data import nnUNetPredictor
        from nnunetv2.inference.export_prediction import convert_predicted_logits_to_segmentation_with_correct_shape
        torch.set_num_threads(4)
        image = read_image(image_path, modality="CT")
        liver = read_image(output / "ai-liver/mask.nii.gz", kind="label")
        crop, slices = crop_to_ai_liver(image, liver)
        write_image(crop, output / "roi-image.nii.gz")
        predictor = nnUNetPredictor(tile_step_size=.5, use_gaussian=True, use_mirroring=False,
            perform_everything_on_device=False, device=torch.device("cpu"),
            verbose=False, verbose_preprocessing=False, allow_tqdm=False)
        model_folder = next((cache / "nnunet/results").glob("Dataset591_*/nnUNetTrainer*"))
        predictor.initialize_from_trained_model_folder(str(model_folder), use_folds=(0,))
        predictor.device = torch.device("cuda", 0)
        predictor.perform_everything_on_device = True
        predictor.network.to(predictor.device)
        state = torch.load(checkpoint, map_location="cpu", weights_only=False)
        predictor.network.load_state_dict(state["network_weights"], strict=True)
        predictor.list_of_parameters = [state["network_weights"]]
        preprocessor = predictor.configuration_manager.preprocessor_class(verbose=False)
        data, _, properties = preprocessor.run_case([str(output / "roi-image.nii.gz")], None,
            predictor.plans_manager, predictor.configuration_manager, predictor.dataset_json)
        logits = predictor.predict_logits_from_preprocessed_data(torch.from_numpy(data))
        segmentation = convert_predicted_logits_to_segmentation_with_correct_shape(logits,
            predictor.plans_manager, predictor.configuration_manager, predictor.label_manager, properties, num_threads_torch=4)
        predictor.plans_manager.image_reader_writer_class().write_seg(segmentation, str(output / "roi-prediction.nii.gz"), properties)
        prediction = read_image(output / "roi-prediction.nii.gz", kind="label")
        assert_same_grid(crop, prediction)
        full = np.zeros(image.data.shape, np.uint8)
        full[slices] = (prediction.data > 0).astype(np.uint8)
        write_image(ImageVolume(full, image.affine, "CT", "label", "label"), output / "mask.nii.gz")
        write_json(output / "label.json", {"scope": "experimental checkpoint output, separate from production label catalog",
            "labels": {"0": {"name": "background"}, "1": {"name": "liver_tumor_candidate", "display_name": "肝肿瘤候选，需人工确认"}}})
        identity = bool(np.allclose(image.affine, np.eye(4)))
        write_json(output / "quality.json", {"empty_result": not bool(full.any()), "manual_review_required": True,
            "source_grid_restored": True, "source_geometry": image.metadata(), "identity_geometry": identity,
            "geometry_note": "Source identity affine; confirm scanner geometry before physical measurements." if identity else None,
            "empty_result_note": "An empty AI result does not establish absence of tumour."})
        result = {**provenance, "status": "success", "gpu": device, "raw_probabilities_threshold": "two-class argmax, no tuned threshold",
            "source_grid_restored": True, "files": {name: sha256_file(output / name) for name in ("mask.nii.gz", "label.json", "quality.json")}}
        write_json(output / "run.json", result)
        return result
    except Exception as exc:
        write_json(output / "failure.json", {"status": "failed", "error": str(exc), "traceback": traceback.format_exc()})
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--study", type=Path, required=True)
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--gpu", type=int, default=0)
    args = parser.parse_args()
    predict(args.workspace, args.study, args.image, args.output, gpu=args.gpu)
