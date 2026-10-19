# backend/algorithms/reconstruction/pipeline.py
import SimpleITK as sitk
import numpy as np
import trimesh
import os

def mask_to_mesh(mask_path: str, label_id: int = 1) -> trimesh.Trimesh:
    """
    读取掩膜并生成三维网格。
    注意：通过 SimpleITK 生成网格，自动处理了物理坐标和方向。
    """
    # 1. 读取掩膜
    print(f"读取掩膜: {mask_path}")
    mask_img = sitk.ReadImage(mask_path)
    
    # 2. 提取特定标签 (默认提取肝脏 label 1)
    binary_mask = sitk.BinaryThreshold(mask_img, lowerThreshold=label_id, upperThreshold=label_id)
    
    # 3. 使用 SimpleITK 的 Marching Cubes 生成网格
    print("生成三维表面...")
    mesh = sitk.MarchingCubes(binary_mask, 0.5, 0.0, 0.0)
    
    # 4. 将 SimpleITK 的网格转换为 trimesh 对象
    vertices = np.array([mesh.GetPoint(i) for i in range(mesh.GetNumberOfPoints())])
    triangles = np.array([mesh.GetCell(i) for i in range(mesh.GetNumberOfCells())])
    
    t_mesh = trimesh.Trimesh(vertices=vertices, faces=triangles, process=False)
    
    # 强制法向朝外（防止模型表面发黑）
    t_mesh.fix_normals()
    
    return t_mesh

# ================= 核心运行逻辑 =================
# 以下为测试代码，有错用于测验 注意：if __name__ 必须顶格写！
if __name__ == "__main__":
    import argparse
    
    # 设置命令行参数解析
    parser = argparse.ArgumentParser()
    parser.add_argument("--mask", required=True, help="输入 mask.nii.gz 路径，或输入 'test' 生成测试球体")
    parser.add_argument("--out", required=True, help="输出 STL 路径")
    parser.add_argument("--label", type=int, default=1, help="目标标签ID")
    args = parser.parse_args()

    # 确保输出文件夹存在（如果不存在，自动创建）
    out_dir = os.path.dirname(args.out)
    if out_dir: # 如果路径包含文件夹层级
        os.makedirs(out_dir, exist_ok=True)

    # 检查是否输入了 "test" 用于测试
    if args.mask == "test":
        print("没有真实数据，生成一个测试球体...")
        
        # 用 trimesh 直接造个球体导出测试
        m = trimesh.creation.icosphere(radius=10)
        m.export(args.out)
        print(f"测试球体已导出至 {args.out}")
        
        # 成功生成球体后，直接退出程序，不再往下走
        exit(0)

    # 如果输入的不是 "test"，则读取真实的 NIfTI 掩膜文件
    print(f"读取真实掩膜文件: {args.mask}")
    m = mask_to_mesh(args.mask, args.label)
    
    # 导出为 STL
    m.export(args.out)
    print(f"真实模型已成功导出至 {args.out}")