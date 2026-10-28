# MedRecon Vue 前端

成员 3 的 Vue 3 + Vite、Element Plus、Three.js 界面。先按 [平台联调说明](../docs/platform-integration.md) 启动后端，再执行：

```powershell
npm ci
npm run dev
```

访问 http://127.0.0.1:5173 。构建命令为 `npm run build`。开发通过 Vite 把 `/api` 转发至 `127.0.0.1:8000`；部署用 Nginx 同源反向代理，页面不写死后端地址。推荐 Node.js 24。

流程：上传/切换病例 → 真实分割任务 → 原图网格切片及掩膜叠加 → 重建任务 → STL LOD、透明度、线框 → 掩膜、清单、Word 下载。质检值直接来自所选 LOD 清单，并显示未检查项。

历史 `streamlit_demo.py` 仅保留迁移提示，原型在 Git 历史中。当前没有人工画笔/擦除、标准轴位 MPR 或多用户权限系统。
