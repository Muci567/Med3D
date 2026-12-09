# 三成员平台联调（更新至 2026-10-29）

当前已继续整合 `main@317e5fb` 的成员二、三新增功能；保留真实 AI、完整 affine 和任务隔离架构，接入多器官选择、网页修正、版本恢复、截图报告及来源登记。最新演示步骤见 [整合演示指南](integrated-demo.md)。下文保留首轮验证事实，最新状态以文末更新为准。

工作分支为 `fix/platform-integration`，合并成员一、二已验证的 `fix/reconstruction-integration` 和成员三的 `main@12f14ff`。上传、分割、重建、展示和导出统一使用真实文件；模拟 Worker 和替代分割/重建实现已移除。

## 三人的交接

- 成员一：`read_image` 负责 NIfTI/DICOM 与 xyz/RAS/mm；`run_segmentation` 提供阈值、RAS 种子区域增长与 TotalSegmentator 肝脏 AI，输出原图网格掩膜、标签和运行记录。
- 成员二：`run_reconstruction` 负责完整 affine、Taubin 平滑、三档 LOD、STL 读回质检、模型清单及 Word 报告。平台传入真实病例编号、模态和源体素体积。
- 成员三：FastAPI 管理病例、任务、受控下载和切片叠加；Vue/Three.js 显示真实任务状态、原图/掩膜、模型、各档质检和下载链接。前端只改变相机观察位置，不移动 STL 顶点。

算法由原模块唯一维护，平台不再把 Otsu 阈值标成 nnU-Net，也不再通过独立重建代码丢弃 affine 或强制缩小网格。

## 本地安装与启动

Python 3.11+；前端推荐 Node.js 24。

```powershell
# 项目根目录。已有环境则继续使用，不要覆盖其中的模型依赖。
python -m venv .venv
.venv/Scripts/python.exe -m pip install -e ".[dev,reconstruction,platform]"
.venv/Scripts/python.exe -m workers.start_worker

# 另开终端，进入 frontend：
npm ci
npm run dev
```

访问 http://127.0.0.1:5173 。API 为 http://127.0.0.1:8000/docs ，健康检查为 `/api/health`。前端使用同源 `/api` URL，经 Vite 转发；不要使用 Vite preview 直接代替配置反向代理的部署。

默认不需要 Redis、GPU 或 AI 权重即可使用阈值和区域增长。肝脏 AI 使用已验证的 TotalSegmentator 2.18.0、CT/HU、CPU 和 3 mm fast 模型。另行安装和预取：

```powershell
.venv/Scripts/python.exe -m pip install -e ".[ai]"
.venv/Scripts/python.exe scripts/prefetch_liver_weights.py
.venv/Scripts/python.exe scripts/fetch_sample.py
```

CPU 环境启用 AI 时，建议在全新 `.venv` 中先安装 PyTorch CPU wheel，再安装项目 AI 依赖：

```powershell
py -3.11 -m venv .venv
.venv/Scripts/python.exe -m pip install --upgrade pip
.venv/Scripts/python.exe -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
.venv/Scripts/python.exe -m pip install -e ".[ai,dev,reconstruction,platform]"
.venv/Scripts/python.exe scripts/check_environment.py
```

`TotalSegmentator` 只是 Python 包；肝脏 AI 还必须在 `MED3D_MODEL_CACHE`（默认 `models/totalsegmentator`）下具备 Dataset297 和 Dataset298 的 `checkpoint_final.pth` 权重。启动后访问 `/api/capabilities` 可看到缺失的是依赖、版本还是权重，不能仅凭 `/api/health` 判断 AI 已就绪。不要在已有包含 CUDA/不同 NumPy 的全局 Python 环境中直接覆盖安装。

PyTorch CPU/CUDA 环境安装细节见 [影像指南](imaging-guide.md)。缺包或缺 Dataset297/298 缓存时，页面禁用肝脏 AI 并提示准备模型；API 推理失败会登记 `FAILED`，不以阈值静默替代。页面默认为 CPU，API 可显式请求 `cpu/gpu/mps`，硬件不支持时任务失败。

1. 选择 NIfTI 文件或 DICOM 文件夹并上传。NIfTI 的 CT/MR 由用户声明；DICOM 用源标签和 HU 校准。多序列文件夹需要填写 Series UID。
2. 选择肝脏 AI、阈值或区域增长。半自动方法需明确阈值，区域增长的种子为 `[[R,A,S], ...]` 毫米 JSON 数组。
3. 提交分割并查看 `PENDING → RUNNING → SUCCESS/FAILED`。体积来自实际目标标签体素数和 affine 行列式。
4. 原图网格 Z 层浏览使用真实层数、窗位/窗宽和掩膜叠加；不是斜向影像的标准轴位 MPR。
5. 提交重建后查看 STL；可切换 LOD、透明度和线框。下载掩膜、分割记录、标签、三档模型、模型清单与 Word 报告。

## 任务与文件

默认根目录为 `workspace/`，可设置 `MED3D_WORKSPACE`；权重目录可设 `MED3D_MODEL_CACHE`。每个病例保存规范化 `source.nii.gz`、原始上传和 `case.json`，每次任务保存单独 `task.json` 与 `result/`。这些均被 Git 忽略。未使用 SQLite/Postgres。

当前是一个 ASGI 进程、一个后台计算线程；服务可响应健康检查和状态查询，算法串行执行以避免模型全局缓存和资源冲突。同一病例的并发请求返回 409；不同病例可排队。**不要使用多个 ASGI worker，也不要让多个服务实例共享同一工作目录。** 正常退出等待任务完成；异常重启将未完成任务登记为 `FAILED/WORKER_RESTARTED`，可以新任务重试，不覆盖旧文件。

重新分割或编辑成功后切换当前掩膜并使旧模型失效，失败则保留原成功结果；创建重建立即解除旧模型当前关联。旧任务文件继续可通过历史任务 URL 下载。重建绑定提交时那次成功分割/编辑及选定标签。下载只接受成功任务的文件白名单，浏览器不接收可自由访问的服务器路径。刷新页面恢复所选病例、最近任务及已发布结果。

## 部署配置

已补齐后端 Dockerfile、前端构建/Nginx 和 Compose；默认安装 `platform,reconstruction`，不启动空转 Redis。前端绑定 `127.0.0.1:8080`，工作目录与权重通过卷保存。

```powershell
docker compose -f deploy/docker-compose.yml up --build
# 需要 AI 时，在构建前设置 MED3D_EXTRAS=platform,reconstruction,ai 并准备权重。
docker compose -f deploy/docker-compose.yml down
```

本机未安装 Docker，容器构建和运行尚未验收。本次实际验收的是 Windows 本地 Python/Node 服务。

## 验证与边界

```powershell
.venv/Scripts/python.exe -m pytest -q
# frontend 目录：npm run build

# 启动服务后，在根目录用真实 CT 重复 HTTP 全流程验收；输出目录须不存在。
.venv/Scripts/python.exe -m scripts.verify_platform `
  --image data/public_example/example_ct.nii.gz `
  --method liver-ai --out outputs/platform_verified_new
```

平台接口回归 16 项：正常/反射斜向 affine、非默认标签、真实掩膜和三档 STL、受控下载、报告内容、DICOM 空间/HU、病例隔离、持久化、进程重启、并发冲突、失败重试、区域增长和 AI 调用链。快速测试对 AI 适配器使用明确的测试替身，不联网下载权重；另用真实 CT 和真实模型做 HTTP 验收。

全量 Python 回归 112 项通过（62 条上游弃用提示），前端生产构建通过；构建仍提示 Element Plus/Three.js 大包，查看器已按需加载。独立 Playwright 经用户允许使用本地 Chrome 验收 1440×1100 桌面及 390×844 手机宽度：页面非空、无框架错误遮罩、上传/分割/模型加载、切片、透明度/线框/LOD、Word 下载、刷新恢复和真实病例切换通过，控制台无错误、无失败请求、手机无横向溢出。截图保存在仓库外的 `.codex_work/platform_ui_qa/`。

本次真实公开 CT 经 HTTP 上传和 CPU 模型生成 41660 个肝脏体素，体积 1124.82 mL；High 网格读回体积约 1123.00924 mL，27342 面。三档低于默认简化门槛，因此相同；简化路径由接口回归的较低上限单独覆盖。源网格一致、STL 读回、清单与 Word 病例编号均通过。公开样例、权重、所有结果留在本地忽略目录 `outputs/platform_verified_20261028/`，可共享的统计见 `docs/experiments/platform-integration-20261028.json`。

首轮真实 AI HTTP 验收发生在最终实现提交前，`run.json` 如实记录当时合并检查点与 dirty 状态。最终实现检查点为 `6366f64`；其测试和页面验收通过。额外的干净提交 AI 复跑遇到主机内存约 94%、可用不足 1 GiB，预处理子进程长时间等待且客户端连接中断；已中断该次复跑并重启服务，任务登记为 `FAILED/WORKER_RESTARTED`，不计入成功验证。未改动此前成功结果，也未把阈值替代 AI。运行真实模型时应先释放足够内存。

仍未实现：用户鉴权/多人服务、病例删除、任务取消、多进程/分布式队列、标准轴位 MPR、STEP/IGS、全局自相交与顶点流形检查。网页画笔、掩膜版本保存/恢复和七目标 AI 已在 2026-10-29 接通；这不代表完整多人协作版本系统。基础质检不等同于完整打印或临床认证；体素/网格体积差异不是独立分割精度。极端 LOD 简化可能触发质量拦截，应调整面数或平滑参数，不会发布成功文件。

历史 Streamlit 原型在 Git 历史中保留，当前入口只提示使用统一 Vue 平台，避免继续依赖不存在的 `edit_mask` 和独立工作区文件。

## 2026-10-29：重建失败时的三维观察

骨阈值案例在 0.5 等值面提取后出现非流形边，基础表面质检会拒绝发布 STL、模型清单与报告。这是重建失败，不能显示为成功。切换分割方法会使旧模型失效；新的分割成功后仍需点击“生成三维模型”。

`GET /api/tasks/{task_id}/surface-preview` 只接受因表面质检失败的重建任务，校验其源分割任务、成功状态及病例归属，返回 `preview_only=true`、`export_allowed=false`、质量记录、源掩膜 SHA256 和 RAS/mm 顶点及面索引。旧任务的预览始终引用该任务原本的掩膜，不改为当前病例的新分割。兼容此前记录的 `INVALID_INPUT` 加固定质检错误前缀；新任务使用 `MESH_QUALITY_FAILED`。

观察路径与正式导出复用同一等值面提取、空间变换和平滑实现，不改变等值面阈值，不删除连通域，不修改原始掩膜，不发布测量或合格模型文件。失败任务原有的 `/files` 下载接口继续返回 409。预览提供的几何可供观察，不代表无法从浏览器获取；它没有正式结果的资格。

页面对失败表面给出中文原因和明显的观察提示，支持旋转、透明度与线框；切换病例或提交新任务立即清除旧预览。正常重建继续提供三档模型与报告。新增真实棋盘格拓扑回归覆盖失败、观察、空间坐标、来源哈希、禁止导出、历史绑定及跨病例拒绝；全量后端回归 168 项通过，前端构建通过（仍有已有的大包提示）。

实际页面验收：原网站当前肝脏 AI 掩膜（41660 体素）重新重建成功，27342 面，可旋转、调透明度并下载 Word。内置浏览器报告 `Local browser use is disabled in Work settings`，按用户既有授权使用独立 Playwright 与本地 Chrome。新观察接口在复制病例的隔离后端 8001 验收，前端保持 `127.0.0.1:5173`，仅测试浏览器转发 API；桌面 1440×1100、手机 390×844、骨失败后预览、透明度、线框、再次重建、切换肝脏时清除旧预览及恢复导出均通过，无控制台错误或失败请求。截图和测试记录位于仓库外 `.codex_work/3d_ui_qa/`。原后端无热加载；停止旧进程被自动审批策略阻止，因此新预览接口仍需正常重启后端后生效，隔离验收不代表原服务已加载新接口。

## 2026-10-29：编辑、多器官与报告整合

- 网页使用注册式 `organs-ai`，按标签显示体积、最大截面、叠加和三维模型；不将 Otsu 或骨阈值标成 AI。
- 修正复用成员一的物理编辑算法，指针经完整 affine 转换，保护其他器官。保存/恢复创建独立任务；源任务变化拒绝旧提交，失败不覆盖原结果。保存后默认自动重建所选器官，也可关闭后手动重建。
- 成员二的报告质检内容使用现有三档 STL 读回结果。未执行的全局自相交、顶点流形检查明确写“未检查”；不通过删掉大部分骨或移动等值面强行通过。原骨阈值失败仍只供观察。
- 成员三的截图报告改为当前成功重建的临时补充下载，不修改已发布报告；显示来源、掩膜哈希和源任务。来源由上传者登记，系统不根据文件名推断真实病例。

本轮隔离服务为前端 `http://127.0.0.1:5174`、后端 `http://127.0.0.1:8001`，使用仓库外 `.codex_work/integrated_demo_workspace_20261029` 中的病例副本。原 5173/8000 服务不是本轮新接口的验收入口。前端通过 `MED3D_API_ORIGIN` 指定代理目标；不得让两个后端共享同一工作目录。

真实多器官页面导入原运行 `e9482b8e-8245-45a7-bb40-5fda527ab5dd` 的七标签结果，校验源影像和掩膜哈希并记录原推理时间。本轮没有重复 AI 推理：主机可用内存约 1.3–1.5 GiB，原运行验证与本轮页面验证分别记录。左肾交互擦除仅改变一个体素（5098→5097），右肾 7035 体素及源 affine 保持不变；编辑后左肾重建 6612 面，截图报告含非空模型图像及真实来源。合成斜向病例单独验证单体素编辑、撤销/重做、恢复、填充与模型失效，不冒充医学数据。

本轮全量后端回归 184 项通过；前端生产构建通过，保留原有大包提示。Playwright/本地 Chrome 覆盖 1440×1100、390×844、编辑/自动重建/恢复、多器官标签、Word 截图报告、失败骨观察与禁止导出；证据在仓库外 `.codex_work/integrated_ui_qa/`。算法精度仍为历史肝脏十例平均 Dice 0.945318，未达到 0.95；肾脏和骨没有独立人工真值，功能验收不等于精度验收。

## 2026-10-30：修复跨视图编辑与分割版本一致性

复查发现正常单次流程之外的三处组合操作问题，现已修复：

- 笔划带上病例、掩膜任务、目标和 Z 层上下文；切换其中任何一项立即清空撤销/重做，保存前再校验。已验证“左肾擦除→撤销→右肾→重做”及“92 层擦除→撤销→93 层→重做”均无法重放旧操作，同一上下文的撤销/重做仍可用。
- 成功分割/编辑的任务响应沿来源链解析 `segmentation_parameters`，兼容既有修正与恢复版本，不修改历史文件。七器官选择及区域增长的 350..650 阈值、RAS 种子、标签 7/名称、填洞与保留前 2 域均在重新打开修正病例后完整恢复。
- 预览核对 `run` 与当前掩膜版本，过期请求返回 409；前端取消过期切片请求并仅显示最新响应。页面重新获得焦点也核对源版本。冲突后隐藏旧模型、阻止编辑并提示刷新；尚未提交的笔划保留到用户明确刷新或丢弃，不自动移到新版本。

全量后端回归 **187 项通过**（73 条上游弃用提示），前端构建通过，仍有既有大包提示。真实 API + Playwright/Chrome 验收桌面 1440×1100 和手机 390×844，覆盖七目标参数恢复、区域增长完整参数、正常与跨视图撤销/重做、两个页面修改冲突、预览 409、刷新清除旧笔划、快速切片、实际保存与自动重建绑定。无页面运行错误，参数恢复补充检查无非预期控制台错误；主动拦截 AI 重新推理请求及过期请求的 422/409 是预期验证结果。

本轮沿用 5174/8001 端口，改用 `.codex_work/regression_workspace_20261030` 的独立病例副本，旧演示副本及原病例保持不动。没有重新运行 AI；没有改变骨失败质量门槛或精度结论。截图和验证记录在仓库外 `.codex_work/fixes_ui_20261030/`。
