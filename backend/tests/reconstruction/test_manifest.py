import trimesh
from pathlib import Path
from backend.io_formats.mesh.manifest import generate_mesh_manifest, save_manifest
from backend.algorithms.quality.mesh_check import check_mesh_quality

# 1. 造一个测试球体
print("生成测试球体...")
m = trimesh.creation.icosphere(radius=10)

# 2. 跑一次质检
print("执行质检...")
report = check_mesh_quality(m)

# 3. 生成清单
print("生成 manifest.json...")
output_path = Path("outputs/test_sphere_from_script.stl")
# 顺便把球体也存一下，方便查看
m.export(output_path)

manifest_data = generate_mesh_manifest(
    mesh=m,
    source_mask_path="fake_mask_for_test.nii.gz",
    output_stl_path=output_path,
    quality_report=report
)

# 4. 保存 JSON
json_path = output_path.with_suffix('.json')
save_manifest(manifest_data, json_path)