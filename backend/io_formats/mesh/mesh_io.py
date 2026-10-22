"""Mesh writers; units and coordinate system are recorded in the manifest."""

from pathlib import Path

from trimesh.exchange.stl import export_stl as stl_bytes, export_stl_ascii


def export_stl(mesh, filepath, binary=True):
    path = Path(filepath)
    path.parent.mkdir(parents=True, exist_ok=True)
    if binary:
        path.write_bytes(stl_bytes(mesh))
    else:
        path.write_text(export_stl_ascii(mesh), encoding="ascii")


def export_obj(mesh, filepath):
    path = Path(filepath)
    path.parent.mkdir(parents=True, exist_ok=True)
    mesh.export(path, file_type="obj")


def export_ply(mesh, filepath):
    path = Path(filepath)
    path.parent.mkdir(parents=True, exist_ok=True)
    mesh.export(path, file_type="ply")
