# 成员 2：重建与联调说明

> 2026-11-04 已整合到病例/任务隔离的平台。最新 HTTP 路由、局部模型编辑与新增验收见 [平台契约](contracts/platform-api.md) 和 [全局整合记录](integration-review-20261104.md)。下方 2026-11-03 的测试数量为当次历史结果。

## 安装与运行

在项目根目录的虚拟环境安装 `python -m pip install -e ".[reconstruction,dev]"`。
平台依赖仍由成员 3 的环境配置维护；HTTP 测试还需要 FastAPI、python-multipart 和 httpx。

命令行：`python -m backend.algorithms.reconstruction.pipeline --mask <掩膜绝对路径> --out <新任务目录绝对路径> --label 1`。
`--out` 也兼容基础 STL 路径，但会生成同名任务子目录，不会直接在已有目录中散落发布文件。
测试：`python -m pytest backend/tests/reconstruction -q`。

## 成员 1 输入接口

- 使用 `read_image(path, kind="label")`；不修改成员 1 的空间实现。
- 数据为 xyz；完整 affine 将索引映射至 RAS/mm，包含 spacing。
- 在索引空间 padding 一层零后提取表面，顶点先减一，再应用完整 affine。
- 标签必须显式选择，0 为背景；不会合并不同组织。空标签抛出 ValueError。
- 边界接触采用零背景封闭；这是假设采集范围外为背景，并不证明器官未被截断。

## 成员 3 调用接口

`run_reconstruction(mask_path, output_dir, *, label_id=1, source_version=None, ...)`
返回 `output_dir`、`manifest_path`、`manifest` 以及 `lods.high/mid/low` 的绝对路径。
目录必须不存在或为空。全部文件生成、质检、STL 读回成功后才整体发布，失败不提供新清单或模型。
非空目录禁止覆盖；旧版本成果由平台保留。输入/质检失败为 ValueError，平台映射 HTTP 400；执行环境错误保留为 500。

`build_3d_model` 是薄适配器，默认兼容返回 Mid 路径；`return_result=True` 返回完整结果。
网页调用 `POST /api/cases/{case_id}/reconstruct`，JSON 可指定 `label_id=2` 和 `source_task_id`，创建202后轮询任务。全局 `/api/reconstruct` 已迁移，不再维护另一套当前掩膜状态。
路由复用算法清单，不另行生成第二种模型清单。清单下载通过已登记的 manifest_path，保留旧成果的下载回退。

## 质量与误差边界

- 默认 `purpose="preview"`：封闭、边/顶点链接、绕序、有限数、退化面等检查失败即阻断。
- 自相交后端尚未验证：明确 `not_checked`，`print_verified=false`，不能宣称可直接打印。
- `purpose="print"` / `"solid"` 为严格策略，目前会因自相交未检查而阻断，不以降低要求实现导出。
- 平滑默认关闭；可显式指定 Taubin 次数。记录原始、清理、平滑和各 LOD 体积。
- 体积基准为前景体素数乘 affine 线性部分行列式绝对值；默认预算为相对误差 <2%。
  预览超预算警告，严格用途阻断；预算不是实测通过承诺。
- 表面距离是有界、确定性顶点采样的双向最近顶点距离，单位 mm；并非连续表面距离或严格 Hausdorff 验收。
- 多连通分量默认全部保留，并记录各分量体积和原因；不默认删除合法骨块，不宣称已解决复杂骨碎片。
- STL 本身无单位字段，单位由清单保证；读回核对 bounds、体积和基础质检。

真实肝脏/骨组织、专用组织尺寸阈值、物理体积噪声策略、精确自相交、连续表面距离和第三方软件读回仍需专项验收。
STEP/IGES、体网格不属于本轮交付。

## 本轮验证记录（2026-11-03）

- 完整后端命令：`python -m pytest backend/tests -q --junitxml=all-tests-results.xml`。
- 实测结果：54 passed，0 failed，0 skipped，耗时 23.60 秒。
- 包括非零原点/各向异性/旋转/反射与边界 padding、327680 面真实简化、STL 读回、失败不发布、
  DOCX 检查限制，以及 HTTP 重建/清单 URL/High 下载/独立报告/400 拒绝与旧模型保留。
- 58 条警告来自 SimpleITK SWIG 和 scikit-image 对 NumPy 2.5 的弃用提示，未造成测试失败。
- 既有体积测试的浮点精确相等断言改为 pytest.approx；未修改成员 1 的空间或体积计算代码。
- 当前环境未找到 npm，且未安装前端 node_modules，因此未执行前端构建或浏览器验收。
- 全部空间/重建测试使用合成数据，不代表真实肝脏、复杂骨组织或临床验收通过。
