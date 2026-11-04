"""Explicit, conservative mesh repair operations."""
from __future__ import annotations

import numpy as np
import trimesh

from backend.algorithms.quality.mesh_check import check_mesh_quality


def repair_mesh(mesh, *, fill_holes=False, remove_self_intersections=False,
                merge_components=False, merge_vertices=True):
    """Repair only requested safe operations and return an auditable log.

    Self-intersection removal and component merging are deliberately rejected:
    neither can be performed safely without changing anatomy or topology.
    """
    if remove_self_intersections:
        raise ValueError("自相交自动修复尚未实现；请保留原网格并人工确认")
    if merge_components:
        raise ValueError("自动合并连通组件被禁止，避免删除或改变合法解剖结构")
    repaired = mesh.copy(); actions = []; rejected = []
    before = check_mesh_quality(repaired)
    if merge_vertices:
        old = len(repaired.vertices); repaired.merge_vertices(); repaired.remove_unreferenced_vertices()
        actions.append({"action": "merge_vertices", "removed_vertices": old - len(repaired.vertices)})
    old_faces = len(repaired.faces)
    repaired.update_faces(repaired.nondegenerate_faces()); repaired.update_faces(repaired.unique_faces())
    repaired.remove_unreferenced_vertices()
    if len(repaired.faces) != old_faces:
        actions.append({"action": "remove_degenerate_and_duplicate_faces", "removed_faces": old_faces - len(repaired.faces)})
    if fill_holes:
        filled = bool(trimesh.repair.fill_holes(repaired))
        actions.append({"action": "fill_holes", "changed": filled, "limitation": "未限制孔洞直径，结果必须重新质检"})
    trimesh.repair.fix_normals(repaired, multibody=True)
    actions.append({"action": "fix_normals_multibody"})
    after = check_mesh_quality(repaired)
    return repaired, {"repair_actions": actions, "rejected_actions": rejected,
                      "before_quality": before, "after_quality": after,
                      "warnings": ["修复不会自动处理自相交、重叠面、非流形拓扑或噪声组件"]}