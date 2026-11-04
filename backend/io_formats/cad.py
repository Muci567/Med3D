"""STEP/IGES export through an installed Open CASCADE based adapter.

The platform must not rename an STL file to pretend it is CAD.  This module
keeps the adapter optional and supports the two Python bindings commonly used
by deployments, plus a FreeCAD command-line fallback.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import tempfile
from pathlib import Path


class CadAdapterUnavailable(RuntimeError):
    """Raised when no Open CASCADE based exporter is installed."""


def _load_valid_mesh(source: Path):
    import numpy as np
    import trimesh

    mesh = trimesh.load_mesh(source, process=False, force="mesh")
    if (
        not isinstance(mesh, trimesh.Trimesh)
        or len(mesh.vertices) == 0
        or len(mesh.faces) == 0
        or not np.isfinite(mesh.vertices).all()
    ):
        raise ValueError("输入 STL 不包含有效三角面")
    return mesh


def _freecad_candidates() -> list[Path]:
    """Return FreeCAD command-line candidates, including the Windows install."""
    candidates: list[Path] = []
    configured = os.environ.get("MED3D_FREECAD_CMD")
    if configured:
        candidates.append(Path(configured))
    for name in ("FreeCADCmd", "freecadcmd", "FreeCADCmd.exe", "freecadcmd.exe"):
        found = shutil.which(name)
        if found:
            candidates.append(Path(found))
    # FreeCAD 1.1 installs freecadcmd.exe next to the GUI executable.  The
    # desktop .lnk is intentionally not executed: Python cannot execute a
    # shortcut as a process, so use its deterministic installation targets.
    candidates.extend([
        Path(r"C:\Program Files\FreeCAD 1.1\bin\freecadcmd.exe"),
        Path(r"C:\Program Files (x86)\FreeCAD 1.1\bin\freecadcmd.exe"),
    ])
    result = []
    seen = set()
    for candidate in candidates:
        key = str(candidate).lower()
        if key not in seen and candidate.is_file():
            seen.add(key)
            result.append(candidate)
    return result


def _export_with_ocp(source: Path, target: Path, fmt: str) -> bool:
    if importlib.util.find_spec("OCP") is None:
        return False
    from OCP.BRep import BRep_Builder
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.TopoDS import TopoDS_Compound
    from OCP.STEPControl import STEPControl_Writer, STEPControl_AsIs
    from OCP.IGESControl import IGESControl_Writer
    mesh = _load_valid_mesh(source)
    # Build a compound of planar triangular faces.  This preserves the actual
    # surface rather than emitting a fake text file; OCC readers can inspect it.
    compound = TopoDS_Compound()
    builder = BRep_Builder()
    builder.MakeCompound(compound)
    from OCP.gp import gp_Pnt
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon
    for face in mesh.faces:
        polygon = BRepBuilderAPI_MakePolygon()
        for index in face:
            x, y, z = mesh.vertices[index]
            polygon.Add(gp_Pnt(float(x), float(y), float(z)))
        polygon.Close()
        builder.Add(compound, BRepBuilderAPI_MakeFace(polygon.Wire()).Face())
    target.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "step":
        writer = STEPControl_Writer()
        writer.Transfer(compound, STEPControl_AsIs)
        status = writer.Write(str(target))
        if int(status) != 1:
            raise RuntimeError("Open CASCADE STEP 写入失败")
    else:
        writer = IGESControl_Writer()
        writer.AddShape(compound)
        if not writer.Write(str(target)):
            raise RuntimeError("Open CASCADE IGES 写入失败")
    return True


def _export_with_freecad(source: Path, target: Path, fmt: str) -> bool:
    _load_valid_mesh(source)
    candidates = _freecad_candidates()
    if not candidates:
        return False
    executable = candidates[0]
    script = (
        "import FreeCAD, Mesh, Part; "
        f"doc=FreeCAD.newDocument(); mesh=Mesh.Mesh({str(source)!r}); "
        "shape=Part.Shape(); shape.makeShapeFromMesh(mesh.Topology, 0.1); "
        "obj=doc.addObject('Part::Feature','ImportedMesh'); obj.Shape=shape; "
        f"Part.export([obj], {str(target)!r}); FreeCAD.closeDocument(doc.Name)"
    )
    # FreeCADCmd versions differ in support for ``-c``; a temporary script is
    # accepted consistently by the Windows and Linux command-line runners.
    with tempfile.NamedTemporaryFile("w", suffix=".py", encoding="utf-8", delete=False) as stream:
        stream.write(script)
        script_path = Path(stream.name)
    try:
        completed = subprocess.run(
            [str(executable), str(script_path)],
            capture_output=True,
            text=True,
            cwd=str(executable.parent),
            timeout=300,
        )
    finally:
        script_path.unlink(missing_ok=True)
    if completed.returncode:
        raise RuntimeError(completed.stderr.strip() or "FreeCAD CAD 转换失败")
    return True


def export_solid(source: str | Path, target: str | Path, *, format: str = "step") -> Path:
    source, target = Path(source), Path(target)
    fmt = format.lower().lstrip(".")
    if fmt not in {"step", "igs"}:
        raise ValueError("format 必须是 step 或 igs")
    if not source.is_file():
        raise FileNotFoundError(f"网格文件不存在: {source}")
    if not (_export_with_ocp(source, target, fmt) or _export_with_freecad(source, target, fmt)):
        raise CadAdapterUnavailable(
            "未安装 Open CASCADE CAD 适配器；请安装 OCP 或配置 FreeCADCmd 后重试"
        )
    if not target.is_file() or target.stat().st_size == 0:
        raise RuntimeError("CAD 适配器未生成有效文件")
    return target