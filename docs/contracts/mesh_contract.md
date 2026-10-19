# 三维重建与输出交接规范（成员 2 交接给成员 3）

本规范定义了三维重建任务完成后，交由平台（前端/Web后端）展示和下载的文件组织结构及数据格式。所有输出必须严格遵循物理单位毫米（mm）与坐标系 RAS。

## 输出文件目录结构

针对一次重建任务（假设针对某病例的 `liver` 标签），后台将生成如下独立目录。注意：清单 JSON 文件与所有的 STL 模型文件必须放在同一目录下。

outputs/
└── case_{case_id}_mesh_{timestamp}/
    ├── liver_high.stl          # 高精度模型（全量面片，用于下载/3D打印）
    ├── liver_mid.stl           # 中等精度（约30万面，前端WebGL默认加载）
    ├── liver_low.stl           # 低精度（约10万面，移动端/缩略图）
    └── liver_manifest.json     # 模型信息清单

## manifest.json 数据结构契约

前端需读取 `manifest.json` 来获取模型信息并初始化三维视图。该 JSON 文件与所有的 STL 文件存放在同一个任务文件夹中，且命名基于基础文件名（例如：模型叫 `liver_high.stl`，则清单统一叫 `liver_manifest.json`）。

数据结构示例：
{
    "version": "1.0",
    "geometry_type": "surface_mesh",
    "coordinate_system": "RAS",
    "unit": "mm",
    "source_mask": "outputs/liver_demo_01/mask.nii.gz",
    "output_file": "outputs/case_1_mesh_1019/liver_high.stl",
    "n_vertices": 45210,
    "n_faces": 90416,
    "volume_mm3": 1124820.5,
    "bbox_mm": [150.2, 120.5, 180.0],
    "quality_check": {
        "passed": true,
        "details": {
            "is_watertight": true,
            "is_manifold": true
        }
    }
}

字段说明：
unit: 永远为 "mm"。前端在加载时，如果模型尺寸显示极小或极大，以该字段为准。
bbox_mm: 模型在 X, Y, Z 轴上的物理包围盒尺寸。前端可根据此数据自动调整相机视口和比例尺。
quality_check.passed: 如果为 false，前端应弹窗提示“模型质量未通过，可能无法用于3D打印”。

## 接口与错误约定

当成员 3 的 Web 后端（或 Worker）调用成员 2 的重建算法时，必须遵循以下约定：

成功状态：算法层执行完毕，不抛出任何异常。返回结果：生成上述第一点定义的目录下所有文件。提供给平台的接口：应将 liver_mid.stl 和 liver_manifest.json 的下载 URL 存储到数据库中，供前端调用。

错误处理约定（质检拦截）：如果生成的网格未通过质检（如水密性、流形性失败），算法层将主动抛出 ValueError 异常，并附带具体的错误信息（例如 ValueError("网格质量不合格：模型不封闭。导出已中止。")）。此时 Web 后端需捕获此异常，向前端返回 HTTP 400 错误码。此时不生成 manifest.json，也不提供任何 STL 下载链接。前端收到 400 后，应弹窗提示用户：“模型质量检查未通过，请返回分割步骤进行修正。”

空间坐标约定：所有传入的坐标参数（如测量工具的点击点）均默认是 RAS 物理坐标（毫米）。导出的 STL 模型顶点坐标直接使用物理坐标。