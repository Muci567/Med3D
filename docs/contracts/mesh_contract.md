# 三维重建输出契约 v1.1

本契约适用于 `fix/reconstruction-integration` 及 `fix/platform-integration`。平台已复用同一重建流程，任务结果将相对文件名映射为下载 URL，详见 [HTTP 契约](platform-api.md)。

## 输入与调用

成员 1 提供原始网格上的 `mask.nii.gz`，背景为 0，肝脏预测标签为 1。成员 2 维护以下函数：

```python
from backend.algorithms.reconstruction.pipeline import run_reconstruction

manifest = run_reconstruction(
    "outputs/liver_ai_verified/mask.nii.gz",
    "outputs/liver_mesh_01/liver.stl",
    label_id=1,
    smoothing_iterations=0,
)
```

只重建所选标签；不自动合并其他标签。用人工标注时应先明确目标标签，不能将 MSD 的肿瘤标签 2 当成肝脏预测标签 1。不存在的标签、背景标签、无效几何信息均报错。

内部复用 `read_image(..., kind="label")`：数组为 xyz，完整 affine 映射至 RAS 毫米。NIfTI 的单位缩放、方向、原点和轴反射均由统一读取层处理；NRRD/MetaImage 的 LPS 转 RAS 沿用同一读取层。禁止在前端再翻转 XY 或把模型平移至原点后仍声称保留原图坐标。

## 文件与路径

```text
outputs/liver_mesh_01/
├── liver_high.stl
├── liver_mid.stl
├── liver_low.stl
├── liver_raw.stl
├── liver_report.docx
└── liver_manifest.json
```

`--out .../liver.stl` 是命名基础，不额外生成 `liver.stl`。high 保留平滑后的完整面片；mid 最多 300000 面，low 最多 100000 面。面数低于限制时复制原网格，三档可以相同。简化后和 STL 读回后均执行基础质检。输出已有同名文件时拒绝覆盖，请选择新任务目录。

清单中的 `output_file`、`lods.*.file` 和 `report_file` 都是相对清单所在目录的文件名，不能作为服务器本地绝对路径直接交给浏览器。平台将它们映射成受控下载 URL。`source_mask` 是来源记录，不是浏览器下载地址。

## 主要清单字段

```json
{
  "version": "1.1",
  "geometry_type": "surface_mesh",
  "coordinate_system": "RAS",
  "unit": "mm",
  "source_mask": "outputs/liver_ai_verified/mask.nii.gz",
  "label_id": 1,
  "output_file": "liver_high.stl",
  "default_lod": "mid",
  "lods": {
    "high": {"file": "liver_high.stl"},
    "mid": {"file": "liver_mid.stl"},
    "low": {"file": "liver_low.stl"}
  },
  "report_file": "liver_report.docx"
}
```

上例只展示路径字段。真实清单还包含：

- 每档读回后的顶点/面片数、体积、RAS 包围盒和质量结果。
- 顶层 `bbox_mm` 为三轴包围盒尺寸，`bounds_ras_mm` 为两行最小/最大坐标；单位均为 mm。
- `processing.source_mask_sha256`、`label_id`、源网格、重建及简化参数、依赖版本、代码提交及 dirty 状态。`--mask test` 标记 `synthetic: true`，不能当真实病例验证。
- `volume_mm3`、`area_mm2` 为平滑后 high 网格几何量。内腔按负向内表面扣除；网格体积与体素体积可能因表面插值和平滑略有不同，不能将差值当成分割精度。
- 平台调用可传入 `case_info` 和 `source_volume_mm3`，使 Word 报告使用实际匿名病例编号、模态和分割体素体积；清单相应增加可选 `source_voxel_volume_mm3`。CLI 默认行为兼容原契约。

## 质检范围与失败语义

`quality_check.scope` 当前为 `surface_with_vertex_links`。已检查非空、有限坐标、合法索引、水密性、每条边恰有两个面、顶点链接是否为单一闭环、面片绕序、正总体积和退化面。尚未实现全局自相交验证，因此：

```json
{
  "passed": true,
  "scope": "surface_with_vertex_links",
  "unchecked": ["self_intersection"],
  "purpose": "preview",
  "print_verified": false,
  "details": {
    "has_self_intersection": null,
    "is_manifold": true,
    "non_manifold_vertices": 0,
    "is_edge_manifold": true
  }
}
```

`passed` 只表示已列出的基础检查通过，不代表全部检查、可直接 3D 打印或临床验证通过。平台应展示检查范围和未检查项，不能将 `null` 渲染成“无自相交/流形”。

质量不合格或输入不合法抛出 `ValueError`；路径、覆盖或写出失败抛出 `OSError` 的子类；缺少可选依赖会报 `ImportError`。独立 CLI 处理运行期错误时返回退出码 2。Web 层负责映射状态码：输入/质检错误可用 400 或 422，依赖/磁盘故障应按服务故障处理，不应全部映射成用户输入错误。

重建结果先在任务父目录内临时生成，成功后发布 STL、报告，最后写出清单。计算、质检或报告失败不发布新的成功文件；已经存在的文件不会覆盖。平台只应在函数成功返回后登记结果，不要扫描处理中目录来推断任务成功。这不是多进程任务锁或断电后的持久化事务；并发和异常进程清理由成员 3 管理。

## 2026-11-04 整合扩展

默认平滑为 0，显式次数仍按既有 Taubin 收缩/扩张对执行，并记录实际 pass 数。保持空腔壳的负体积，不将所有连通壳强行朝外。

可将第二参数改为新目录：返回 `output_dir/manifest_path/manifest/lods`；STL 基础文件路径调用仍直接返回 manifest。两种形式调用同一重建实现。目录模式整目录发布；基础文件模式保留原文件名与清单最后发布规则。CLI 与网页均不覆盖旧成果。

每档增加 `errors`：以原始体素体积为基准的相对体积误差，以及相对原始表面的有界双向最近顶点采样距离。默认 2% 是预算，不是所有模型均已实测达到的承诺。超预算在预览中警告，严格用途阻断；`purpose=print|solid` 也因自相交未检查而阻断。采样距离不是连续表面距离或严格 Hausdorff 距离。

`raw_file` 保留平滑前表面；`processing` 和报告保留来源、空腔策略、参数和依赖。多组织分离复用同一入口，任一标签失败不发布整批结果。
