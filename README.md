# Med3D
医学影像三维分割与重建项目

项目按三人协作开发。在 `fix/platform-integration` 联调分支中，成员 1 的影像分割、成员 2 的 RAS/mm 三维重建与导出、成员 3 的 FastAPI/Vue 平台已串联为真实任务流程。

完整系统启动与验收见 [平台联调说明](docs/platform-integration.md)，接口见 [HTTP 契约](docs/contracts/platform-api.md)，给老师演示的顺序见 [整合演示指南](docs/integrated-demo.md)。基本流程为：登记来源并上传 NIfTI/DICOM → 单/多器官分割 → 原图/掩膜叠加与手动修正 → 按标签三维重建 → 查看和下载三档 STL、清单及 Word 报告。修正与恢复均另存版本，成功模型可生成当前视角截图报告。

2026-11-04 三人最新代码的合并、问题修复与验收见 [全局整合记录](docs/integration-review-20261104.md)。网页已采用三栏布局，接通已有组织分离、中心线叠加、连通域修正、局部模型编辑和只读版本树；派生成果沿用病例任务隔离，不再维护全局当前掩膜。默认平滑关闭，自相交仍未验证，不宣称可以直接打印。

```powershell
.venv/Scripts/python.exe -m pip install -e ".[dev,reconstruction,platform]"
.venv/Scripts/python.exe -m workers.start_worker
# 另一个终端，在 frontend 目录执行：
npm ci
npm run dev
```

打开 http://127.0.0.1:5173 。真实肝脏及注册多器官 AI 另需 `ai` 依赖和模型权重；阈值/区域增长不需要权重。平台当前为本地单进程任务队列，支持物理画笔、擦除、封闭区域填充与掩膜版本恢复；不支持多 ASGI worker、任务取消或多用户鉴权。2026-10-29 的隔离整合验收使用前端 5174、后端 8001 和原病例的独立副本，详见演示指南。

CPU 环境启用 AI 时，建议在全新 `.venv` 中先安装 PyTorch CPU wheel，再安装项目 AI 依赖：

```powershell
py -3.11 -m venv .venv
.venv/Scripts/python.exe -m pip install --upgrade pip
.venv/Scripts/python.exe -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
.venv/Scripts/python.exe -m pip install -e ".[ai,dev,reconstruction,platform]"
.venv/Scripts/python.exe scripts/check_environment.py
```

`TotalSegmentator` 只是 Python 包；肝脏 AI 还必须在 `MED3D_MODEL_CACHE`（默认 `models/totalsegmentator`）下具备 Dataset297 和 Dataset298 的 `checkpoint_final.pth` 权重。启动后访问 `/api/capabilities` 可看到缺失的是依赖、版本还是权重，不能仅凭 `/api/health` 判断 AI 已就绪。不要在已有包含 CUDA/不同 NumPy 的全局 Python 环境中直接覆盖安装。

三人先阅读：[项目目录与分工说明](docs/team-architecture.md)。其中明确各目录负责人、交接文件、首个开发任务与 Git 协作方式。

从这里开始：[影像与算法开发指南](docs/imaging-guide.md)。

成员 1 的新增验证流程：[带人工标注的肝脏 CT 与批量评测](docs/batch-evaluation.md)。

成员 1 最新算法交付：[58 标签、种子辅助路径、多边形蒙版及保存前校验](docs/member1-next-delivery.md)。新增数据集、权重和完整计算结果优先留在可用服务器，本地仅保留代码、来源/哈希、实验摘要与必要预览；每次任务前运行 `python -m scripts.probe_member1_servers` 检查两台服务器。注册能力、功能验证、独立精度与网页接入分别记录。

成员 1 专项扩展：[视神经、喉软骨、肝肿瘤 AI 与逐组织人工标注评测](docs/member1-specialty.md)。通过独立的 `specialty-segment`／`cohort-evaluate` 接口交付，适用范围、患者训练重叠、空结果和人工真值缺口均单独记录，不代表网页已经接入或所有神经／软骨／肿瘤均已完成。

十例实际评测、低分原因排查和后处理对比见 [10 例验证记录](docs/liver-validation-10.md)。

实际运行与测试范围见 [首版验证记录](docs/verification.md)。

影像与三维重建联调、运行命令及职责边界见 [重建联调说明](docs/reconstruction-integration.md)，输出字段见 [模型契约](docs/contracts/mesh_contract.md)。

开源来源及修改说明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。原技术文档描述的是完整目标，不代表全部能力已经实现。

开发约定：每次较大改动前确认已有 Git 检查点；完成并测试后提交新的检查点。原始影像、模型权重及完整运行结果优先保存在服务器，不提交到 Git；既有本地忽略目录保留用于旧结果复现。
