# Med3D
医学影像三维分割与重建项目

项目按三人协作开发。在 `fix/platform-integration` 联调分支中，成员 1 的影像分割、成员 2 的 RAS/mm 三维重建与导出、成员 3 的 FastAPI/Vue 平台已串联为真实任务流程。

完整系统启动与验收见 [平台联调说明](docs/platform-integration.md)，接口见 [HTTP 契约](docs/contracts/platform-api.md)。基本流程为：上传 NIfTI/DICOM → 分割 → 原图/掩膜叠加 → 三维重建 → 查看和下载三档 STL、清单及 Word 报告。

```powershell
.venv/Scripts/python.exe -m pip install -e ".[dev,reconstruction,platform]"
.venv/Scripts/python.exe -m workers.start_worker
# 另一个终端，在 frontend 目录执行：
npm ci
npm run dev
```

打开 http://127.0.0.1:5173 。真实肝脏 AI 另需 `ai` 依赖和模型权重；阈值/区域增长不需要权重。平台当前为本地单进程任务队列，不支持多 ASGI worker、任务取消、人工画笔版本或多用户鉴权。

三人先阅读：[项目目录与分工说明](docs/team-architecture.md)。其中明确各目录负责人、交接文件、首个开发任务与 Git 协作方式。

从这里开始：[影像与算法开发指南](docs/imaging-guide.md)。

成员 1 的新增验证流程：[带人工标注的肝脏 CT 与批量评测](docs/batch-evaluation.md)。

十例实际评测、低分原因排查和后处理对比见 [10 例验证记录](docs/liver-validation-10.md)。

实际运行与测试范围见 [首版验证记录](docs/verification.md)。

影像与三维重建联调、运行命令及职责边界见 [重建联调说明](docs/reconstruction-integration.md)，输出字段见 [模型契约](docs/contracts/mesh_contract.md)。

开源来源及修改说明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。原技术文档描述的是完整目标，不代表全部能力已经实现。

开发约定：每次较大改动前确认已有 Git 检查点；完成并测试后提交新的检查点。原始影像、模型权重、运行结果保存在本地忽略目录，不提交到 Git。
