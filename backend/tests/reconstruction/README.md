# 重建与输出测试

负责人：成员 2。测试覆盖完整 affine、反射、边界 padding、非流形顶点、LOD 简化、交付读回、失败发布、Word 内容、HTTP 接口、路径排序/导出和显式网格修复。运行 `python -m pytest backend/tests/reconstruction -q`；HTTP 测试需要平台依赖。

随实现添加：已知几何体重建、非零原点/旋转方向/各向异性/反射 affine、网格物理尺寸与法向、标签对应、质量异常、格式导出与第三方读回。与现有影像回归测试共同运行。
