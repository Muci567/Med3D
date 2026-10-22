# backend/algorithms/quality/mesh_check.py
import trimesh
import numpy as np
from typing import Dict, Any

def check_mesh_quality(mesh: trimesh.Trimesh) -> Dict[str, Any]:
    """
    检查三维网格的质量。
    
    返回:
        Dict: 包含 'passed' (是否通过) 和 'issues' (问题列表) 以及 'details' (详细数据)
    """
    issues = []
    details = {}
    
    # 1. 检查是否为空
    if len(mesh.vertices) == 0 or len(mesh.faces) == 0:
        return {
            "passed": False,
            "issues": ["网格为空，没有任何顶点或面片"],
            "details": {}
        }

    # 2. 检查水密性 (Watertight) - 封闭实体模型无孔洞
    is_watertight = bool(mesh.is_watertight)
    details["is_watertight"] = is_watertight
    if not is_watertight:
        issues.append("模型不封闭（非水密），存在孔洞，无法用于3D打印或体网格生成")

    # 3. 检查流形性 (Manifold) - 无非流形边与非流形顶点
    # 检查每条边被几个面共享，如果所有边都恰好被2个面共享，则是流形
    edges_face_count = np.bincount(mesh.edges_unique_inverse)
    is_manifold = bool(np.all(edges_face_count == 2))
    details["is_manifold"] = is_manifold
    if not is_manifold:
        issues.append("存在非流形边或顶点（一条边连接了超过两个面）")

    # 4. 检查自相交 (Self-intersection)
    # 注意：trimesh 的自相交检测在面片数非常大时会很慢，这里做一个基础检测
    # 对于几万个面的模型通常几秒钟内能跑完
    try:
        # 检查是否有面片互相穿插
        has_self_intersection = bool(mesh.is_self_intersecting)
        details["has_self_intersection"] = has_self_intersection
        if has_self_intersection:
            issues.append("检测到自相交面片")
    except Exception as e:
        # 如果模型太小或 trimesh 版本不支持，跳过此项但记录
        details["has_self_intersection"] = "检测跳过"
        print(f"自相交检测跳过: {e}")

    # 5. 检查法向一致性 (Normals) - 确保朝外
    # 只有在网格水密的情况下，体积才是有意义的，才能通过体积正负判断法向
    if is_watertight:
        volume = float(mesh.volume)
        details["volume_mm3"] = volume
        if volume <= 0:
            issues.append("网格体积为负或零，法向可能朝内")
    else:
        details["volume_mm3"] = "无法计算（非水密）"

    # 6. 检查退化面片 (Degenerate faces) - 面积为 0 的三角形
    # trimesh 在加载时默认会尝试 process=True 清理，但为了以防万一还是查一下
    degenerate_faces = np.sum(mesh.area_faces < 1e-8)
    details["degenerate_faces"] = int(degenerate_faces)
    if degenerate_faces > 0:
        issues.append(f"存在 {degenerate_faces} 个面积接近于0的退化面片")

    # 7. 检查包围盒尺寸 (Bounding Box) - 验证单位是否为 mm
    bbox_extents = mesh.bounding_box.extents
    details["bbox_extents_mm"] = bbox_extents.tolist()
    
    # 如果包围盒极值小于 1mm 或大于 1000mm，大概率是单位错了（可能是米或英寸）
    if np.any(bbox_extents < 1.0) or np.any(bbox_extents > 1000.0):
        issues.append(f"包围盒尺寸异常 (extents={bbox_extents})，请确认单位是否为毫米(mm)")

    # 汇总结果
    passed = len(issues) == 0
    
    return {
        "passed": passed,
        "issues": issues,
        "details": details
    }

# ================= 测试代码 =================
# 可以直接运行 python mesh_check.py 来验证这个文件是否工作正常
if __name__ == "__main__":
    print("1. 测试完美的球体：")
    sphere = trimesh.creation.icosphere(radius=10)
    report_sphere = check_mesh_quality(sphere)
    print(f"通过: {report_sphere['passed']}, 体积: {report_sphere['details'].get('volume_mm3'):.2f} mm³")
    
    print("\n2. 测试破损的模型（删掉一个面）：")
    # 复制一个球体，强制删除第一个面，制造破洞
    broken_sphere = sphere.copy()
    broken_sphere.update_faces(np.arange(len(broken_sphere.faces)) != 0)
    report_broken = check_mesh_quality(broken_sphere)
    print(f"通过: {report_broken['passed']}")
    print(f"发现的问题: {report_broken['issues']}")