# backend/io_formats/mesh/mesh_io.py
import trimesh
from pathlib import Path

def export_stl(mesh: trimesh.Trimesh, filepath: Path, binary: bool = True) -> None:
    """
    导出为 STL 格式（默认二进制，单位mm）
    """
    filepath = Path(filepath)
    filepath.parent.mkdir(parents=True, exist_ok=True)
    if binary:
        filepath.write_bytes(trimesh.exchange.stl.export_stl(mesh))
    else:
        filepath.write_text(trimesh.exchange.stl.export_stl_ascii(mesh), encoding="ascii")
    print(f"已导出 STL: {filepath}")

def export_obj(mesh: trimesh.Trimesh, filepath: Path) -> None:
    """
    导出为 OBJ 格式（保留顶点和面片）
    """
    mesh.export(filepath, file_type='obj')
    print(f"已导出 OBJ: {filepath}")

def export_ply(mesh: trimesh.Trimesh, filepath: Path) -> None:
    """
    导出为 PLY 格式（支持标量场）
    """
    mesh.export(filepath, file_type='ply')
    print(f"已导出 PLY: {filepath}")