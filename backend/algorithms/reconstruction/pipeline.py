# backend/algorithms/reconstruction/pipeline.py
import os
import datetime
from pathlib import Path
import SimpleITK as sitk
import numpy as np
import trimesh
from skimage import measure

# 导入你写好的所有模块
from backend.io_formats.mesh.mesh_io import export_stl
from backend.algorithms.quality.mesh_check import check_mesh_quality
from backend.algorithms.reconstruction.lod_generator import generate_lods
from backend.io_formats.mesh.manifest import generate_mesh_manifest, save_manifest
from backend.algorithms.geometry.measure import calculate_mesh_volume_area
from backend.io_formats.reports.report_gen import generate_report

def mask_to_mesh(mask_path: str, label_id: int = 1) -> trimesh.Trimesh:
    """
    读取掩膜并生成三维网格，包含光顺、简化和强制质检。
    【针对老师意见修改】：增强了非流形结构的自动修复逻辑。
    """
    print(f"读取掩膜: {mask_path}")
    mask_img = sitk.ReadImage(mask_path)
    
    # 1. 提取数组和物理信息
    binary_array = (sitk.GetArrayFromImage(mask_img) == label_id)
    spacing = mask_img.GetSpacing() # 顺序是 (x, y, z)
    origin = mask_img.GetOrigin()
    
    # 2. 使用 skimage 生成网格
    print("生成三维表面 (Marching Cubes)...")
    verts, faces, normals, values = measure.marching_cubes(
        binary_array.astype(np.float32), level=0.5, spacing=(spacing[2], spacing[1], spacing[0])
    )
    
    # 加上原点偏移
    verts += np.array(origin)
    t_mesh = trimesh.Trimesh(vertices=verts, faces=faces, process=False)
    
    print(f"原始网格面片数: {len(t_mesh.faces)}")
    
    # ================= 【老师意见：核心修复逻辑】 =================
    print("正在执行网格自动修复 (处理骨头碎片与非流形结构)...")
    
    # 1. 移除重复顶点、退化面片和孤立顶点
    t_mesh.merge_vertices()
    t_mesh.remove_degenerate_faces()
    t_mesh.remove_unreferenced_vertices()
    
    # 2. 尝试自动补洞 (对开放边界进行缝合)
    try:
        trimesh.repair.fill_holes(t_mesh)
    except Exception as e:
        print(f"  - 补洞修复跳过: {e}")
        
    # 3. 尝试修复法向
    trimesh.repair.fix_normals(t_mesh)

    # 4. 光顺与简化 (放在修复之后，防止光顺放大破洞)
    print("执行网格光顺...")
    t_mesh = t_mesh.smoothed(iterations=15, lamb=0.5)
    
    if len(t_mesh.faces) > 300000:
        print("执行网格简化...")
        t_mesh = t_mesh.simplify_quadric_decimation(face_count=300000)
        print(f"简化后网格面片数: {len(t_mesh.faces)}")
        
    t_mesh.fix_normals()
    # ==========================================================

    # 5. 强制质检（老师强调：不能关闭质检强行导出）
    print("正在执行导出前质量检查...")
    report = check_mesh_quality(t_mesh)
    if not report["passed"]:
        print("\n❌ 质检不通过！阻断导出。问题如下：")
        for issue in report["issues"]:
            print(f"  - {issue}")
        # 抛出异常，阻止后续的导出和生成报告
        raise ValueError(f"网格质量不合格，无法生成合规模型。问题：{report['issues']}")
    
    print("✅ 质检通过！网格具备导出条件。")
    return t_mesh

# ================= 下面的主程序保持不变 =================
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--mask", required=True, help="输入 mask.nii.gz 路径，或输入 'test' 生成测试球体")
    parser.add_argument("--out", required=True, help="输出基础路径（如 outputs/liver.stl）")
    parser.add_argument("--label", type=int, default=1, help="目标标签ID")
    args = parser.parse_args()

    out_dir = os.path.dirname(args.out)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    # 获取网格
    if args.mask == "test":
        print(">>> 没有真实数据，生成一个测试球体...")
        m = trimesh.creation.icosphere(subdivisions=4, radius=10)
        m.fix_normals()
    else:
        try:
            m = mask_to_mesh(args.mask, args.label)
        except Exception as e:
            print(f"程序中止: {e}")
            exit(1)

    # 核心大串联
    print("\n>>> 1. 计算体积和面积...")
    vol, area = calculate_mesh_volume_area(m)
    print(f"模型体积: {vol:.2f} mm³, 表面积: {area:.2f} mm²")

    print("\n>>> 2. 生成并导出三档 LOD 模型...")
    lods_dict = generate_lods(m, Path(args.out))
    
    print("\n>>> 3. 生成 manifest.json 清单...")
    report = check_mesh_quality(m) 
    manifest_path = str(args.out).replace(".stl", "_manifest.json")
    manifest_data = generate_mesh_manifest(
        mesh=m,
        source_mask_path=args.mask,
        output_stl_path=args.out,
        quality_report=report
    )
    save_manifest(manifest_data, Path(manifest_path))

    print("\n>>> 4. 生成 Word 报告...")
    case_info = {
        "anon_code": "TEST-0001" if args.mask == "test" else Path(args.mask).parent.name,
        "body_part": "骨骼" if args.label == 2 else "肝脏",
        "modality": "CT",
        "timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    }
    measurements = {"表面积": f"{area:.2f} mm²"}
    volume_data = {"重建体积": vol}
    
    report_path = str(args.out).replace(".stl", "_report.docx")
    generate_report(
        case_info=case_info,
        output_path=report_path,
        screenshot_path=None, 
        measurements=measurements,
        volume_data=volume_data,
        quality_report=report  # <--- 【重要修正】把质检报告传入生成器
    )

    print(f"\n流程彻底跑通！所有文件已保存在 {out_dir} 目录下。")