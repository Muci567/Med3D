# 平台集成回归

安装 `.[dev,platform,reconstruction]` 后运行 `python -m pytest backend/tests/platform -q`。

使用真实小型合成影像执行 HTTP 上传、成员一分割、成员二重建、三档 STL 读回和报告下载；覆盖反射/斜向 affine、标签传递、DICOM、持久化、并发冲突、失败和重启。AI 适配器测试使用明确的测试替身，不在快速回归中下载/运行大模型。

真实 AI 的独立 HTTP 功能验收使用 `python -m scripts.verify_platform`，参数及已验证结果见 [平台联调说明](../../../docs/platform-integration.md)。
