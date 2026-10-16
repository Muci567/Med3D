# Web 前端

负责人：成员 3。当前为目录骨架，没有 `package.json`、页面实现或可运行应用。

技术文档建议 Vue 3 + TypeScript + Vite、Pinia 和 vtk.js。由成员 3 确认后初始化、补充依赖锁文件和启动说明。

- `src/views/`：病例、处理、结果等页面。
- `src/components/viewer/`：二维影像与三维模型查看器。
- `src/components/segmentation/`：参数操作、画笔、擦除和填充。
- `src/api/`：后端接口调用，字段与 `docs/contracts/` 对齐。
- `src/stores/`：病例、当前标签、编辑会话及任务状态。
- `src/router/`：页面路由。
- `src/types/`：TypeScript 领域与接口类型。
- `src/utils/`：通用工具。
- `src/styles/`、`src/assets/`、`public/`：样式和静态资源。
- `tests/`：后续前端测试。

先用成员 1 的固定影像与掩膜、成员 2 的固定模型完成显示，再接入真实任务。明确 RAS/LPS、单位和网格对应，不在页面中凭经验翻转轴。影像叠加使用源影像与原始网格上的 `mask.nii.gz`。

整体交接见 [分工说明](../docs/team-architecture.md)。
