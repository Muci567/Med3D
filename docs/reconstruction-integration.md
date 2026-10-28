# 影像分割与三维重建联调

## 分工边界

成员 1 负责输出合法的影像与掩膜、标签语义、xyz/RAS mm 空间信息以及分割验证；可以牵头做跨模块联调。成员 2 负责掩膜到网格、平滑/简化、模型质检、几何测量、导出和对应测试。成员 3 负责服务编排、任务状态、结果文件与 URL 管理以及前端展示。

本次接口兼容修复放在 `fix/reconstruction-integration`，不改变原来的职责。成员 2 后续继续维护重建目录；任何一方修改共享的空间约定或模型清单，应同步调整交接测试。原 `feat/imaging-algorithms`、`feat/reconstruction` 和 `main` 均保留。大改动前的合并检查点为 `7045c19`。

## 安装与运行

在项目根目录执行；重建依赖是可选组，不影响只运行影像分割的安装。

```powershell
.venv/Scripts/python.exe -m pip install -e ".[dev,reconstruction]"

.venv/Scripts/python.exe -m backend.algorithms.reconstruction.pipeline `
  --mask outputs/liver_ai_verified/mask.nii.gz `
  --out outputs/liver_mesh_01/liver.stl `
  --label 1

.venv/Scripts/python.exe -m pytest -q
```

`outputs/liver_ai_verified/` 是已有的真实 CT 分割结果，按 [影像指南](imaging-guide.md) 在本地生成，不随 Git 分发。输出路径已存在同名文件时会拒绝覆盖，重复运行请换目录。安装后也可用 `.venv/Scripts/med3d-reconstruct.exe` 代替上述 `python -m ...`。

`--smoothing-iterations 0` 可关闭平滑；默认 10 对 Taubin 收缩/扩张步骤。默认 mid/low 限制分别为 300000/100000 面，可通过 `--mid-faces`、`--low-faces` 调整。high 不在 LOD 前提前简化。

`--mask test` 只用于生成明确标记的合成球体，不能代替真实掩膜联调。输出字段、路径和错误处理见 [模型契约 v1.1](contracts/mesh_contract.md)。

## 本次修复

- 用 scikit-image Marching Cubes 替换不存在的 `SimpleITK.MarchingCubes`，用 Trimesh Taubin 平滑替换不存在的 `Trimesh.smoothed`。
- 复用影像统一读取层，正确应用完整 affine，支持本次 Windows 中文 NIfTI 路径。边界填零后正确扣除补边坐标偏移。
- 显式处理反射 affine 的面片绕序，保留内腔的负向内表面，避免把空腔体积加到组织上。
- 修正 STL 二进制导出接口；补全 LOD 文件映射、实际文件读回统计、标签、来源哈希和参数。
- 每档分别做基础质检，写明未检查项；先暂存所有产物，再发布成功清单，拒绝覆盖已有结果。
- 将输出目录改用 pytest 临时目录，去掉测试收集时写文件的副作用；新增真实标签掩膜、斜向/反射 affine、毫米单位、内腔、文件读回、失败与覆盖保护回归测试。

## 已验证范围

真实输入为 `outputs/liver_ai_verified/mask.nii.gz`，标签 1、原网格 3 mm。最终产物位于本地 `outputs/integration_verified_20261022/`，在干净实现提交 `5572257` 下通过已安装的 `med3d-reconstruct.exe` 入口生成。三个 STL 均为 27342 面；该样例低于简化门槛，因此三档相同，简化路径由额外的低面数上限回归测试覆盖。

此样例 high 网格体积约 1123.01 mL，源掩膜体素体积为 1124.82 mL，相差约 -0.16%。STL 读回后水密、绕序一致、总体积为正，模型清单引用的文件均存在。该结果是处理流程和几何一致性的功能验证，不是独立人工真值验证、打印认证或临床结论。

完整回归为 95 项通过，其中重建相关 22 项，原影像算法 73 项。60 条警告来自 SimpleITK SWIG 和 scikit-image 对 NumPy 2.5 的弃用提示，未隐藏或忽略。测试日志位于本地 `outputs/integration_check_20261022/fixed_all_tests.txt`。

可随 Git 共享的 [验证记录](experiments/reconstruction-integration-20261022.json) 保存实现提交、源掩膜及导出文件 SHA256、读回面数/体积、RAS 包围盒、参数、依赖版本和测试数量，不包含影像或模型文件。

自相交和顶点流形检查仍待成员 2 实现，外部软件人工验收仍待后续完成。2026-10-28 平台已接入同一重建流程，Web 模型查看及真实任务服务见 [平台联调说明](platform-integration.md)。上面的 95 项是 10 月 22 日检查点的历史验证数。
