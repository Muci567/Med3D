# backend/io_formats/mesh/mesh_io.py
import trimesh
from pathlib import Path
import numpy as np

SUPPORTED_IMPORT_FORMATS = {".stl", ".obj", ".ply"}


def import_mesh(filepath: Path, *, coordinate_system="RAS", unit="mm") -> trimesh.Trimesh:
    """Import a surface mesh with explicit metadata; never infer CAD units."""
    path = Path(filepath)
    if path.suffix.lower() not in SUPPORTED_IMPORT_FORMATS:
        if path.suffix.lower() in {".step", ".stp", ".iges", ".igs"}:
            raise ValueError("STEP/IGES 导入尚未实现，不能通过修改后缀伪造 CAD 支持")
        raise ValueError(f"不支持的网格格式: {path.suffix or '<无扩展名>'}")
    if coordinate_system != "RAS" or unit != "mm":
        raise ValueError("当前网格接口只接受已声明的 RAS/mm 坐标")
    try:
        mesh = trimesh.load_mesh(path, process=False, force="mesh")
    except Exception as exc:
        raise ValueError(f"无法读取网格: {path.name}") from exc
    if not isinstance(mesh, trimesh.Trimesh) or not len(mesh.vertices) or not len(mesh.faces):
        raise ValueError("输入文件不包含有效三角网格")
    if not np.isfinite(mesh.vertices).all() or np.any(mesh.faces < 0) or np.any(mesh.faces >= len(mesh.vertices)):
        raise ValueError("输入网格包含非法顶点或面索引")
    mesh.metadata.update({"coordinate_system": coordinate_system, "unit": unit, "source_file": path.name})
    return mesh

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