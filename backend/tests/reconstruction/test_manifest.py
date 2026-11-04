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
    assert saved["quality_check"]["scope"] == "surface_with_vertex_links"
    assert saved["quality_check"]["details"]["has_self_intersection"] is None


def test_basic_checks_do_not_claim_unimplemented_checks():
    mesh = trimesh.creation.icosphere(radius=10)
    quality = check_mesh_quality(mesh)
    assert quality["passed"]
    assert quality["details"]["is_edge_manifold"] is True
    assert quality["details"]["is_manifold"] is True
    assert quality["details"]["non_manifold_vertices"] == 0
    assert "vertex_manifold" not in quality["unchecked"]
    assert "self_intersection" in quality["unchecked"]
    mesh.update_faces(list(range(1, len(mesh.faces))))
    quality = check_mesh_quality(mesh)
    assert not quality["passed"]
    assert not quality["details"]["is_watertight"]


def test_readback_reuse_still_rejects_a_different_broken_lod(tmp_path):
    mesh = trimesh.creation.icosphere(radius=10)
    high, mid, low = [tmp_path / f"{level}.stl" for level in ("high", "mid", "low")]
    for path in (high, mid, low):
        export_stl(mesh, path)
    manifest = generate_mesh_manifest(mesh, "mask.nii.gz", high, check_mesh_quality(mesh),
                                       lod_paths={"high": high, "mid": mid, "low": low})
    manifest["lods"]["high"]["quality_check"]["warnings"].append("only high")
    assert "only high" not in manifest["lods"]["low"]["quality_check"]["warnings"]
    mesh.update_faces(list(range(1, len(mesh.faces))))
    export_stl(mesh, low)
    with pytest.raises(ValueError, match="Exported low"):
        generate_mesh_manifest(mesh, "mask.nii.gz", high, check_mesh_quality(mesh),
                               lod_paths={"high": high, "mid": mid, "low": low})
