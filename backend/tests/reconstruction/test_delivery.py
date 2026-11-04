import json
from pathlib import Path

import numpy as np
import pytest
import trimesh
from docx import Document

from backend.algorithms.volume import ImageVolume
from backend.algorithms.reconstruction.pipeline import mask_to_mesh, run_reconstruction
from backend.algorithms.reconstruction.lod_generator import build_lod_meshes
from backend.algorithms.quality.mesh_check import check_mesh_quality
from backend.algorithms.geometry.measure import angle_between_vectors, calculate_mesh_volume_area
from backend.io_formats.images import write_image
from backend.io_formats.mesh.mesh_io import export_stl
from backend.io_formats.reports.report_gen import generate_report


def volume_fixture():
    data = np.zeros((14, 18, 22), dtype=np.uint8)
    data[0:9, 3:15, 5:19] = 2  # Boundary contact and asymmetric shape.
    affine = np.array([[0, -2, 0, 41], [1.5, 0, 0, -23], [0, 0, 3, 17], [0, 0, 0, 1.]])
    return ImageVolume(data, affine, kind="label")


@pytest.mark.parametrize("reflection", [1, -1])
def test_full_affine_and_padding(reflection):
    vol = volume_fixture()
    affine = vol.affine.copy()
    affine[:3, 0] *= reflection
    vol = ImageVolume(vol.data, affine, kind="label")
    mesh = mask_to_mesh(vol, 2)
    corners = np.array([[x, y, z] for x in [-.5, 8.5] for y in [2.5, 14.5] for z in [4.5, 18.5]])
    world = corners @ affine[:3, :3].T + affine[:3, 3]
    np.testing.assert_allclose(mesh.bounds, [world.min(axis=0), world.max(axis=0)])
    assert mesh.volume > 0 and mesh.is_watertight and mesh.is_winding_consistent
    with pytest.raises(ValueError, match="为空"):
        mask_to_mesh(vol, 1)


def test_delivery_and_roundtrip(tmp_path):
    source = tmp_path / "mask.nii.gz"
    write_image(volume_fixture(), source)
    result = run_reconstruction(source, tmp_path / "task", label_id=2, source_version="mask-v2")
    manifest = json.loads(Path(result["manifest_path"]).read_text(encoding="utf-8"))
    root = tmp_path / "task"
    assert manifest["source_version"] == "mask-v2"
    assert manifest["coordinate_system"] == "RAS" and manifest["unit"] == "mm"
    assert len(manifest["source_sha256"]) == 64
    assert (root / manifest["output_file"]).is_file()
    assert (root / manifest["raw_file"]).is_file()
    for lod in manifest["lods"].values():
        mesh = trimesh.load_mesh(root / lod["file"])
        assert len(mesh.faces) == lod["n_faces"]
        assert mesh.volume == pytest.approx(lod["volume_mm3"], rel=1e-5)
        assert lod["quality_check"]["passed"]
        assert not lod["quality_check"]["print_verified"]
        assert isinstance(lod["errors"]["relative_volume_error"], float)
    text = "\n".join(p.text for p in Document(root / manifest["report_file"]).paragraphs)
    assert "未检查" in text and "误差统计" in text and "mask-v2" in text
    with pytest.raises(ValueError, match="禁止覆盖"):
        run_reconstruction(source, root, label_id=2)


def test_failure_does_not_publish(tmp_path, monkeypatch):
    import backend.algorithms.reconstruction.pipeline as pipeline
    source = tmp_path / "mask.nii.gz"
    write_image(volume_fixture(), source)
    def fail(*args, **kwargs):
        raise RuntimeError("injected report failure")
    monkeypatch.setattr(pipeline, "generate_report", fail)
    with pytest.raises(RuntimeError, match="injected"):
        run_reconstruction(source, tmp_path / "failed", label_id=2)
    assert not (tmp_path / "failed").exists()
    assert not list(tmp_path.glob(".reconstruction-*"))


def test_strict_purpose_blocks_unverified_delivery(tmp_path):
    source = tmp_path / "mask.nii.gz"
    write_image(volume_fixture(), source)
    with pytest.raises(ValueError, match="自相交"):
        run_reconstruction(source, tmp_path / "strict", label_id=2, purpose="print")
    assert not (tmp_path / "strict").exists()


def test_quality_rejections():
    box = trimesh.creation.box()
    broken = box.copy()
    broken.update_faces(np.arange(len(box.faces)) != 0)
    assert not check_mesh_quality(broken)["passed"]
    with pytest.raises(ValueError):
        calculate_mesh_volume_area(broken)
    inside = box.copy()
    inside.invert()
    assert not check_mesh_quality(inside)["passed"]
    second = box.copy()
    second.apply_translation([1, 1, 1])
    touching = trimesh.util.concatenate([box, second])
    touching.merge_vertices()
    quality = check_mesh_quality(touching)
    assert quality["details"]["non_manifold_edges"] == 0
    assert quality["details"]["non_manifold_vertices"] == 1
    assert not quality["passed"]
    assert check_mesh_quality(box)["passed"]
    assert not check_mesh_quality(box, purpose="print")["passed"]


def test_measure_invalid_inputs():
    for value in ([0, 0, 0], [1, 2], [float("nan"), 1, 2]):
        with pytest.raises(ValueError):
            angle_between_vectors(value, [1, 0, 0])


def test_lod_full_high_and_real_decimation():
    sphere = trimesh.creation.icosphere(subdivisions=7, radius=20)
    assert len(sphere.faces) == 327680
    lods = build_lod_meshes(sphere)
    assert len(lods["high"].faces) == len(sphere.faces)
    assert len(lods["mid"].faces) <= 300000
    assert len(lods["low"].faces) <= 100000
    for mesh in lods.values():
        assert check_mesh_quality(mesh)["passed"]


@pytest.mark.parametrize("binary", [True, False])
def test_stl_export(tmp_path, binary):
    path = tmp_path / "box.stl"
    export_stl(trimesh.creation.box(), path, binary=binary)
    assert trimesh.load_mesh(path).volume == pytest.approx(1)


def test_missing_report_check_is_unknown(tmp_path):
    path = tmp_path / "report.docx"
    generate_report({}, str(path), quality_report={"passed": False, "issues": ["测试失败原因"]})
    text = "\n".join(p.text for p in Document(path).paragraphs)
    assert "未检查" in text and "测试失败原因" in text and "未完成" in text


def test_platform_adapter_matches_member1_volume(tmp_path):
    from backend.app.services.pipeline_service import build_3d_model
    source = tmp_path / "mask.nii.gz"
    write_image(volume_fixture(), source)
    result = build_3d_model(str(source), str(tmp_path / "platform"), label_id=2,
                            source_version="platform-version", return_result=True)
    assert result["lods"]["mid"].endswith("model_mid.stl")
    assert result["manifest"]["source_version"] == "platform-version"