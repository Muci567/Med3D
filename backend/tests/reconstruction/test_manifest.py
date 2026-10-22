import json

import pytest

trimesh = pytest.importorskip("trimesh")

from backend.algorithms.quality.mesh_check import check_mesh_quality
from backend.io_formats.mesh.manifest import generate_mesh_manifest, save_manifest
from backend.io_formats.mesh.mesh_io import export_stl


def test_manifest_references_existing_relative_files(tmp_path):
    mesh = trimesh.creation.icosphere(radius=10)
    output = tmp_path / "liver_high.stl"
    export_stl(mesh, output)
    manifest = generate_mesh_manifest(mesh, "mask.nii.gz", output, check_mesh_quality(mesh), label_id=7)
    save_manifest(manifest, tmp_path / "liver_manifest.json")
    saved = json.loads((tmp_path / "liver_manifest.json").read_text(encoding="utf-8"))
    assert (tmp_path / saved["output_file"]).is_file()
    assert saved["label_id"] == 7
    assert saved["unit"] == "mm" and saved["coordinate_system"] == "RAS"
    assert saved["lods"]["high"]["n_faces"] == len(mesh.faces)
    assert saved["quality_check"]["scope"] == "basic_surface"
    assert saved["quality_check"]["details"]["has_self_intersection"] is None


def test_basic_checks_do_not_claim_unimplemented_checks():
    mesh = trimesh.creation.icosphere(radius=10)
    quality = check_mesh_quality(mesh)
    assert quality["passed"]
    assert quality["details"]["is_edge_manifold"] is True
    assert quality["details"]["is_manifold"] is None
    assert "vertex_manifold" in quality["unchecked"]
    mesh.update_faces(list(range(1, len(mesh.faces))))
    quality = check_mesh_quality(mesh)
    assert not quality["passed"]
    assert not quality["details"]["is_watertight"]
