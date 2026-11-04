"""Preview acceptance is not print certification."""
from collections import defaultdict

import numpy as np
from backend.algorithms.quality.self_intersection import find_self_intersections


def _nonmanifold_vertices(faces, vertex_count):
    # The link of each closed manifold vertex is a single degree-two cycle.
    links = [[] for _ in range(vertex_count)]
    for a, b, c in faces:
        links[a].append((b, c))
        links[b].append((c, a))
        links[c].append((a, b))
    bad = 0
    for edges in links:
        if not edges:
            bad += 1
            continue
        graph = defaultdict(list)
        for a, b in edges:
            graph[a].append(b)
            graph[b].append(a)
        visited, stack = set(), [next(iter(graph))]
        while stack:
            node = stack.pop()
            if node not in visited:
                visited.add(node)
                stack.extend(graph[node])
        if len(visited) != len(graph) or any(len(v) != 2 for v in graph.values()):
            bad += 1
    return bad


def check_mesh_quality(mesh, *, purpose="preview", min_extent_mm=None):
    if purpose not in {"preview", "print", "solid"}:
        raise ValueError("purpose must be preview, print or solid")
    issues, warnings, details = [], [], {}
    report = {"passed": False, "purpose": purpose, "print_verified": False,
              "issues": issues, "warnings": warnings, "details": details, "checks": {}}
    vertices, faces = np.asarray(mesh.vertices), np.asarray(mesh.faces)
    if (vertices.ndim != 2 or vertices.shape[1:] != (3,) or not len(vertices)
            or faces.ndim != 2 or faces.shape[1:] != (3,) or not len(faces)):
        issues.append("网格为空或顶点/面形状非法")
        return report
    if (not np.isfinite(vertices).all() or not np.issubdtype(faces.dtype, np.integer)
            or faces.min() < 0 or faces.max() >= len(vertices)):
        issues.append("顶点非有限数或面索引非法")
        return report
    counts = np.bincount(mesh.edges_unique_inverse)
    details.update(boundary_edges=int(np.sum(counts == 1)),
                   non_manifold_edges=int(np.sum(counts > 2)),
                   non_manifold_vertices=_nonmanifold_vertices(faces, len(vertices)),
                   is_watertight=bool(mesh.is_watertight),
                   winding_consistent=bool(mesh.is_winding_consistent),
                   degenerate_faces=int(np.sum(mesh.area_faces <= 1e-10)),
                   bbox_extents_mm=mesh.extents.tolist())
    details["is_manifold"] = bool(np.all(counts == 2) and details["non_manifold_vertices"] == 0)
    for key, message in (("is_watertight", "模型不封闭"),
                         ("is_manifold", "存在边界或非流形边/顶点"),
                         ("winding_consistent", "面绕序不一致")):
        if not details[key]:
            issues.append(message)
    if details["degenerate_faces"] or not np.isfinite(mesh.area_faces).all():
        issues.append("存在退化面或非有限面积")
    volume = float(mesh.volume) if mesh.is_watertight else None
    details["volume_mm3"] = volume
    if volume is not None and (not np.isfinite(volume) or volume <= 0):
        issues.append("体积非有限数、零或负，法向可能朝内")
    components = mesh.split(only_watertight=False)
    details["connected_components"] = len(components)
    details["components"] = [
        {"faces": len(c.faces), "volume_mm3": float(abs(c.volume)) if c.is_watertight else None,
         "action": "retained", "reason": "默认保留，不能将合法小结构当作噪声删除"}
        for c in components]
    if min_extent_mm is not None and np.any(mesh.extents < np.asarray(min_extent_mm)):
        issues.append("尺寸低于调用方配置的组织阈值")
    self_intersection = find_self_intersections(mesh)
    report["checks"]["self_intersection"] = self_intersection
    details["has_self_intersection"] = self_intersection["intersections"] > 0 if self_intersection["status"] == "checked" else "unknown"
    if self_intersection["status"] == "inconclusive":
        warnings.append("自相交检查达到安全上限，结果未知")
        if purpose != "preview": issues.append("严格用途要求完成自相交验证")
    elif self_intersection["intersections"]:
        issues.append("存在非相邻三角面自相交")
    if purpose != "preview":
        # Exact intersection checking is not equivalent to professional STL
        # repair, printability or CAD-solid validation.
        issues.append("严格用途的自相交检查仍需要专业修复和第三方读回验收")
        warnings.append("专业打印/CAD 自相交验收未完成；当前结果仅为几何三角面对检查")
    report["passed"] = not issues
    return report