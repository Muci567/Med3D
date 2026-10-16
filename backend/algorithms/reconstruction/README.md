# 三维重建

负责人：成员 2。当前仅为目录占位。

在此实现标签掩膜到独立组织网格、平滑与简化。复用 `backend.algorithms.volume.ImageVolume` 的空间契约，将完整 affine 应用于顶点，输出 RAS 毫米坐标。计算代码独立于数据库、Web 和文件写出。

首个交付为肝脏掩膜的表面重建及已验证的物理尺寸。文件写出位于 `backend/io_formats/mesh/`，测试位于 `backend/tests/reconstruction/`。整体交接见 [分工说明](../../../docs/team-architecture.md)。
