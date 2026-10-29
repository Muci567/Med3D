"""Assemble local teacher-demo files; nothing is uploaded or published."""
import argparse
import json
from pathlib import Path
import shutil

from backend.model_adapters import sha256_file
from backend.io_formats.images import read_image
from backend.pipeline import volume_digest
from backend.pipeline import git_revision, write_json


def build(showcase, output):
    root = Path(__file__).resolve().parents[1]
    showcase, output = Path(showcase).resolve(), Path(output).resolve()
    if output.exists():
        raise FileExistsError("Delivery directory must be new.")
    # Verify all pinned images/annotations before copying, not just filenames.
    pins = json.loads((root / "scripts/liver_validation_sources.json").read_text(encoding="utf-8"))
    pinned = {item["name"]: item for item in pins["members"]}
    public = root / "data/public_example"
    source = json.loads((public / "source.json").read_text(encoding="utf-8"))
    if sha256_file(public / "example_ct.nii.gz") != source["sha256"]:
        raise ValueError("Public regression image hash changed.")
    for case in (0, 45):
        for folder in ("imagesTr", "labelsTr"):
            name = f"Task03_Liver/{folder}/liver_{case}.nii.gz"
            if sha256_file(root / "data/msd_liver" / name) != pinned[name]["sha256"]:
                raise ValueError(f"Pinned image/annotation changed: {name}")
    verification = json.loads((showcase / "ai_verification_final/verification.json").read_text(encoding="utf-8"))
    second = json.loads((showcase / "msd_liver_0_verification/verification.json").read_text(encoding="utf-8"))
    compatibility = json.loads((showcase / "liver_compatibility/run.json").read_text(encoding="utf-8"))
    baseline = json.loads((root / "outputs/liver_ai_verified/run.json").read_text(encoding="utf-8"))
    if (volume_digest(read_image(showcase / "liver_compatibility/mask.nii.gz", kind="label"))
            != baseline["mask_volume_sha256"] or compatibility["mask_volume_sha256"] != baseline["mask_volume_sha256"]):
        raise ValueError("Single-organ liver compatibility check failed.")
    for result in (verification, second):
        if not all(item["status"] == "success" for item in result["reconstruction"]):
            raise ValueError("A planned reconstruction is blocked; inspect verification before creating a successful demo package.")
    batch = json.loads((root / "outputs/liver_validation_10_20261017/report.json").read_text(encoding="utf-8"))
    output.mkdir(parents=True, exist_ok=False)
    cases = output / "cases"
    regression = cases / "public_regression"
    regression.mkdir(parents=True)
    shutil.copy2(public / "example_ct.nii.gz", regression / "input.nii.gz")
    write_json(regression / "source.json", source)
    shutil.copytree(showcase / "ai_registered", regression / "segmentation")
    shutil.copytree(showcase / "ai_verification_final", regression / "verification")
    shutil.copytree(showcase / "liver_compatibility", regression / "liver_single_target")
    shutil.copytree(showcase / "bone_review", output / "bone_threshold_review")
    shutil.copytree(root / "outputs/member1_edit_verified_20261029_final", output / "edit_demo")
    shutil.copytree(root / "outputs/liver_ai_verified", output / "edit_original")
    rows = []
    for case in (0, 45):
        case_id = f"msd_liver_{case}"
        destination = cases / case_id
        destination.mkdir(parents=True)
        shutil.copy2(root / f"data/msd_liver/Task03_Liver/imagesTr/liver_{case}.nii.gz", destination / "input.nii.gz")
        shutil.copy2(root / f"data/msd_liver/Task03_Liver/labelsTr/liver_{case}.nii.gz", destination / "liver_human_reference.nii.gz")
        shutil.copytree(root / f"outputs/liver_validation_10_20261017/predictions/{case_id}", destination / "liver_baseline")
        evaluation = next(row for row in batch["cases"] if row["case_id"] == case_id)
        write_json(destination / "liver_baseline_evaluation.json", evaluation)
        write_json(destination / "source.json", {
            "dataset": pins["dataset"], "license": pins["license"], "citation": pins["citation"],
            "archive_url": pins["archive_url"], "revision": pins["mirror_revision"],
            "image": pinned[f"Task03_Liver/imagesTr/liver_{case}.nii.gz"],
            "annotation": pinned[f"Task03_Liver/labelsTr/liver_{case}.nii.gz"],
            "reference_labels": {"0": "background", "1": "liver", "2": "cancer"},
            "evaluation_target": "Reference union {1,2} vs prediction label 1; not tumour segmentation",
            "kidney_or_bone_ground_truth": False,
        })
        if case == 0:
            shutil.copytree(showcase / "msd_liver_0_ai", destination / "registered_ai")
            shutil.copytree(showcase / "msd_liver_0_verification", destination / "verification")
        rows.append({"case_id": case_id, "liver_baseline_dice": evaluation["metrics"]["dice"],
                     "kidneys_functionally_verified": case == 0})
    for name in ("CC-BY-SA-4.0.txt", "Apache-2.0.txt"):
        if (root / "third_party" / name).exists():
            (output / "licenses").mkdir(exist_ok=True)
            shutil.copy2(root / "third_party" / name, output / "licenses" / name)
    evidence = output / "evidence"
    evidence.mkdir()
    (evidence / "experiments").mkdir()
    for name in ("liver-validation-10-20261017.json", "mask-edit-integration-20261029.json", "member1-showcase-20261029.json"):
        shutil.copy2(root / "docs/experiments" / name, evidence / "experiments" / name)
    for name in ("member1-showcase.md", "mask-editing.md", "liver-validation-10.md"):
        shutil.copy2(root / "docs" / name, evidence / name)
    readme = """# 成员一：老师演示包

本目录为本地公开数据演示成果，原始下载、模型权重不发布到 Git。

1. 打开 cases/public_regression/verification/native-slice-previews.png 查看七类标签切片叠加。
2. cases/public_regression/segmentation 提供独立标签编号、RAS/mm 原图网格掩膜和参数记录。
3. cases/public_regression/verification/meshes 提供七类模型及现有基础质检；肝脏接触扫描上边界，骨结构接触下边界，体积均为扫描范围内的标签体积。
4. cases/msd_liver_0 提供第二例左右肾与肝脏 AI、模型、真实 CT，以及仅针对肝脏的人工参考标签。
5. cases/msd_liver_45 提供第三例公开 CT、肝脏基线预测及人工参考；不为它捏造肾脏验证结果。
6. bone_threshold_review 精确复现 300..3000 HU 的失败案例，保留全部连通域、原掩膜和诊断，给成员二复查。
7. edit_original 和 edit_demo 提供编辑、补画与恢复示例；有意修改一个体素验证流程，不代表临床修正或精度提升。

肝脏既有十例宏平均 Dice 0.945318，低于 0.95 设计目标；便利取样且模型训练重叠未知，不能称独立留出集。肾脏与骨组织本轮没有人工真值，只完成所列病例的功能与重建验证。网格未检查自相交、顶点流形，不能声明完整打印质量。

源数据来源、SHA256 与引用在各病例 source.json；MSD 采用 CC-BY-SA-4.0。上游回归影像不推定具有单独影像许可，原始影像仅在本地使用。包内是三例 CT，不能将同一例的多个器官算作多个患者或最终全部学科验收。

成员三接入网页仍需完成：新增目标选择、逐标签显隐/重建、画笔交互、当前版本原子切换。此包可以通过影像查看器与模型查看器直接检查，既有网页尚未接入这些新功能。

delivery-manifest.json 记录各文件的相对路径、字节数和 SHA256，可用于搬动目录后的完整性核查。
"""
    (output / "README.md").write_text(readme, encoding="utf-8")
    files = [{"file": path.relative_to(output).as_posix(), "bytes": path.stat().st_size, "sha256": sha256_file(path)}
             for path in sorted(output.rglob("*")) if path.is_file()]
    manifest = {"schema_version": "1.0", "status": "assembled", "git": git_revision(),
                "case_count": 3, "cases": [{"case_id": "public_regression", "registered_targets": 7}, *rows],
                "kidney_functional_case_count": 2, "independent_kidney_accuracy": "not evaluated",
                "single_target_liver_unchanged": True,
                "liver_mean_dice": batch["summary"]["metrics"]["dice"]["mean"],
                "bytes": sum(item["bytes"] for item in files), "files": files}
    write_json(output / "delivery-manifest.json", manifest)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("showcase", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    manifest = build(args.showcase, args.output)
    print(json.dumps({key: value for key, value in manifest.items() if key != "files"}, indent=2))
