# backend/algorithms/reconstruction/pipeline.py
from backend.io_formats.mesh.mesh_io import export_stl
from backend.io_formats.mesh.manifest import generate_mesh_manifest, save_manifest
import SimpleITK as sitk
import numpy as np
import trimesh
import os
import sys

# 导入刚刚写好的质检模块
# 注意：这里导入必须依赖你当前运行的目录结构
from backend.algorithms.quality.mesh_check import check_mesh_quality


def mask_to_mesh(mask_path: str, label_id: int = 1) -> trimesh.Trimesh:
    """
    读取掩膜并生成三维网格，包含光顺、简化和质量检查。
    """
    # 1. 读取掩膜
    print(f"读取掩膜: {mask_path}")
    mask_img = sitk.ReadImage(mask_path)
    
    # 2. 提取特定标签
    binary_mask = sitk.BinaryThreshold(mask_img, lowerThreshold=label_id, upperThreshold=label_id)
    
    # 3. Marching Cubes 生成网格
    print("生成三维表面...")
    mesh = sitk.MarchingCubes(binary_mask, 0.5, 0.0, 0.0)
    
    # 4. 转换为 trimesh 对象
    vertices = np.array([mesh.GetPoint(i) for i in range(mesh.GetNumberOfPoints())])
    triangles = np.array([mesh.GetCell(i) for i in range(mesh.GetNumberOfCells())])
    t_mesh = trimesh.Trimesh(vertices=vertices, faces=triangles, process=False)
    
    # ================= 核心进阶功能 =================
    
    print(f"原始网格面片数: {len(t_mesh.faces)}")
    
    # 5. 光顺（消除阶梯感）
    print("执行网格光顺...")
    t_mesh = t_mesh.smoothed(iterations=15, lamb=0.5)
    
    # 6. 简化（控制面片数，方便前端加载）
    if len(t_mesh.faces) > 300000:
        print("执行网格简化...")
        t_mesh = t_mesh.simplify_quadric_decimation(face_count=300000)
        print(f"简化后网格面片数: {len(t_mesh.faces)}")
        
    # 强制法向朝外
    t_mesh.fix_normals()
    
    # 7. 质检拦截
    print("正在执行导出前质量检查...")
    report = check_mesh_quality(t_mesh)
    
    if not report["passed"]:
        print("\n❌ 质检不通过！阻断导出。问题如下：")
        for issue in report["issues"]:
            print(f"  - {issue}")
        # 抛出异常，阻止后续导出
        raise ValueError("网格质量不合格，导出已中止。")
    else:
        print("✅ 质检通过！网格具备导出条件。")
    
    return t_mesh

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--mask", required=True, help="输入 mask.nii.gz 路径，或输入 'test' 生成测试球体")
    parser.add_argument("--out", required=True, help="输出 STL 路径")
    parser.add_argument("--label", type=int, default=1, help="目标标签ID")
    args = parser.parse_args()

    # 确保输出文件夹存在
    out_dir = os.path.dirname(args.out)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    if args.mask == "test":
        print("没有真实数据，生成一个测试球体...")
        m = trimesh.creation.icosphere(radius=10)
        
        # 即使是测试球体，我们也让它走一遍质检流程
        print("正在执行导出前质量检查...")
        report = check_mesh_quality(m)
        if report["passed"]:
            print("✅ 测试球体质检通过！")
            m.export(args.out)
            print(f"测试球体已导出至 {args.out}")
        else:
            print(f"❌ 测试球体质检失败: {report['issues']}")
        exit(0)

    print(f"读取真实掩膜文件: {args.mask}")
    try:
        m = mask_to_mesh(args.mask, args.label)
        
        # 1. 重新执行一次质检，为了获取详细报告放进 manifest
        from backend.algorithms.quality.mesh_check import check_mesh_quality
        report = check_mesh_quality(m)
        
        # 2. 导出 STL
        m.export(args.out)
        print(f"🎉 真实模型已成功导出至 {args.out}")
        
        # 3. 生成并保存 manifest.json
        # 假设 manifest 和模型在同一个目录下
        manifest_path = str(args.out).replace(".stl", "_manifest.json")
        manifest_data = generate_mesh_manifest(
            mesh=m,
            source_mask_path=args.mask,
            output_stl_path=args.out,
            quality_report=report
        )
        save_manifest(manifest_data, Path(manifest_path))
        
    except ValueError as e:
        print(f"程序中止: {e}")