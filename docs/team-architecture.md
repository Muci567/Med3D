# 项目目录与分工说明

本说明用于三人并行开发 Med3D。在 `fix/platform-integration` 中，成员 1 的影像与算法、成员 2 的三维重建及导出、成员 3 的 API、前端和本地任务队列已联通。启动和验收见 [平台联调说明](platform-integration.md)，算法空间约定见 [重建联调说明](reconstruction-integration.md)。

目前按角色分工，具体姓名由小组自行对应：成员 1 为影像与算法，成员 2 为三维重建与输出，成员 3 为平台与前端。

## 总体目录

下面省略缓存、虚拟环境、部分已有文件和说明文件。带“占位”的目录等待对应成员实现；`.gitkeep` 使空目录能够随 Git 保存。

```text
Med3D/
├── backend/
│   ├── algorithms/
│   │   ├── volume.py              # 成员 1：统一空间对象，已有实现
│   │   ├── preprocess.py          # 成员 1：影像预处理，已有实现
│   │   ├── segmentation.py        # 成员 1：半自动分割，已有实现
│   │   ├── metrics.py             # 成员 1：分割评测，已有实现
│   │   ├── reconstruction/        # 成员 2：掩膜到三维网格及 LOD
│   │   ├── quality/               # 成员 2：基础网格质量检查
│   │   └── geometry/              # 成员 2：几何测量
│   ├── io_formats/
│   │   ├── images.py              # 成员 1：影像格式读写，已有实现
│   │   ├── dicom.py               # 成员 1：DICOM 导入，已有实现
│   │   ├── mesh/                  # 成员 2：模型读写与清单
│   │   └── reports/               # 成员 2：Word 测量报告
│   ├── app/                       # 成员 3：FastAPI、病例与本地异步任务
│   │   ├── core/                  # 配置、日志、安全、异常
│   │   ├── api/v1/                # HTTP 路由
│   │   ├── models/                # 数据库模型
│   │   ├── schemas/               # 请求与响应结构
│   │   ├── services/              # 业务编排、文件与版本管理
│   │   └── tasks/                 # 异步任务定义
│   ├── tests/
│   │   ├── test_*.py              # 成员 1：已有回归测试
│   │   ├── reconstruction/        # 成员 2：重建与格式回归测试
│   │   └── platform/              # 成员 3：接口与跨模块集成测试
│   ├── model_adapters.py          # 成员 1：模型加载与推理，已有实现
│   ├── pipeline.py                # 成员 1：影像分割流程，已有实现
│   ├── batch.py                   # 成员 1：批量推理、评测与报告，已有实现
│   └── cli.py                     # 成员 1：独立命令行，已有实现
├── frontend/                      # 成员 3：Vue 3 + Element Plus + Three.js
│   ├── public/
│   ├── src/
│   │   ├── views/                 # 病例、影像处理、结果等页面
│   │   ├── components/
│   │   │   ├── viewer/            # 二维、三维查看器
│   │   │   └── segmentation/      # 分割控制、画笔与修正工具
│   │   ├── api/                   # 后端接口调用
│   │   ├── stores/                # 页面与任务状态
│   │   ├── router/                # 页面路由
│   │   ├── types/                 # TypeScript 类型
│   │   ├── utils/                 # 通用工具
│   │   ├── styles/                # 样式
│   │   └── assets/                # 源码使用的静态资源
│   └── tests/
├── workers/                       # 成员 3：API 与内置计算队列启动入口
├── deploy/                        # 成员 3：Compose、后端 Dockerfile
├── scripts/                       # 已有样例与权重下载脚本，共享
├── docs/
│   ├── team-architecture.md       # 本说明
│   ├── imaging-guide.md           # 成员 1 上手与算法调用
│   ├── verification.md            # 成员 1 已有验证记录
│   └── contracts/                # 三人共同维护的交接约定
├── data/                          # 本地影像，不入 Git
├── models/                        # 本地模型权重，不入 Git
├── outputs/                       # 本地运行结果，不入 Git
├── third_party/                   # 开源许可文件
├── THIRD_PARTY_NOTICES.md          # 开源来源与修改记录
├── pyproject.toml                 # 当前 Python 包与依赖
└── README.md                      # 项目入口
```

现有预处理、分割代码使用平铺的 `.py` 文件，不再同时新建同名包目录，避免 Python 导入歧义。`backend/app/models/` 保存数据库模型代码；根目录 `models/` 保存本地 AI 权重，两者用途不同。

## 成员 1 影像与算法

主责为影像读取、空间信息、预处理、分割与分割精度评测。主要维护 `volume.py`、`preprocess.py`、`segmentation.py`、`metrics.py`、`model_adapters.py`、`pipeline.py`、`batch.py`、`cli.py` 以及 `io_formats/images.py`、`io_formats/dicom.py`。

已有功能及运行方法见 [影像与算法开发指南](imaging-guide.md)，已验证范围见 [首版验证记录](verification.md)。不要把技术文档里的所有算法目标视为已经完成。

对外提供源影像、标签掩膜、标签字典和处理记录。已补充 RAS/mm 画笔、擦除、区域填充及不可覆盖的子版本保存/恢复接口，见 [掩膜编辑交接说明](mask-editing.md)。前端画笔操作、当前版本切换、并发控制及 API 由成员 3 接入。

成员一续交付还提供 58 个固定 AI 标签、多边形蒙版、编辑预校验和种子辅助路径/分支图；新接口、真实验证、未支持的专项组织及服务器优先的数据流程见 [续交付清单](member1-next-delivery.md)。注册数量不等于精度达标。新增功能的页面/API 接入仍由成员三完成，体网格及 STEP/IGS 仍由成员二推进。

## 成员 2 三维重建与输出

当前已提供统一重建与发布入口，平台适配器已接入；接口和质量限制见 [重建联调指南](reconstruction-guide.md)。预览基础检查不代表完成真实病例、打印或第三方软件验收。

主要维护 `backend/algorithms/reconstruction/`、`quality/`、`geometry/`，以及 `backend/io_formats/mesh/`、`reports/` 和 `backend/tests/reconstruction/`。

具体职责：

- 将分割掩膜转换为各组织独立的三维网格，正确应用空间 affine。
- 实现网格平滑、简化和质量检查，保留来源及参数。
- 实现 STL 等模型读写、几何测量及相关报告。
- 后续推进四面体体网格、STEP/IGS 适配和实际读回验证。
- 向成员 3 提供用于三维展示的模型文件及质量、测量数据。

联调分支已验证成员 1 肝脏掩膜到平滑网格和三档 STL 的文件流程，空间约定有斜向、轴反射及单位测试。成员 2 后续继续负责更完整的网格质检及第三方软件人工验收，再按优先级推进其他格式。

重建计算应独立于数据库和 Web 框架；文件写出由 `io_formats/mesh/` 负责，业务调用由成员 3 的服务层负责。不要将三维重建逻辑写入影像分割的 `pipeline.py`。

`geometry/` 预留几何计算位置，个性化植入物设计属于后续扩展，优先级低于分割、重建与导出流程。STEP/IGS 需要有效的格式适配与读回验证，修改后缀不能计作实现。

## 成员 3 平台与前端

主要维护 `backend/app/`、`frontend/`、`workers/`、`deploy/`、`backend/tests/platform/` 和 `frontend/tests/`。

具体职责：

- 实现病例和文件管理接口、任务提交与状态查询、结果下载。
- 实现影像显示、三维查看、组织显隐与分割参数操作页面。
- 实现画笔、擦除、填充等交互及不可变掩膜版本管理。
- 将成员 1 的分割、成员 2 的重建接入后台任务；页面展示真实进度与错误。
- 完成配置、日志、必要权限、Worker 启动与部署。

实际采用 FastAPI、Vue 3 JavaScript + Vite、Element Plus 和 Three.js。任务使用单个后台计算线程并持久化 JSON 状态，不依赖 Redis/Celery；多进程部署和取消尚未实现。目录树中 router、stores、数据库与编辑器目录仍为后续预留，不代表已实现。

已完成上传 NIfTI/DICOM、真实算法任务提交与状态查询、原图/掩膜叠加、三维 LOD 查看、STL/清单/Word 下载，以及基础画笔、擦除、填充和不可变版本保存/恢复。重复分割会解除旧重建关联但保留历史文件。完整多人版本管理尚未实现；新增多边形、编辑预校验和路径展示仍需接入。

## 首轮交接约定

### 成员 1 交给成员 2 和成员 3

已有 `segment` 命令输出：

- `mask.nii.gz`：原始源网格上的分割结果，0 为背景。
- `label.json`：标签编号、语义和颜色。
- `run.json`：源网格、结果网格、处理参数、体积及代码和模型版本。
- `preprocessed.nii.gz`：算法输入影像，可能改变了网格。

查看原图与掩膜叠加时使用原始影像和 `mask.nii.gz`；不能默认用 `preprocessed.nii.gz` 与掩膜直接叠加。当前可联调样例为本地 `data/public_example/example_ct.nii.gz` 和 `outputs/liver_ai_verified/`；这些目录不入 Git，其他同学需按算法指南下载样例并生成结果。

内部数组顺序为 `(x,y,z)`，affine 映射到 RAS 毫米。以 nibabel 读取 NIfTI 时使用文件的完整 affine，不再额外翻转左右轴。与 SimpleITK 的 LPS/zyx 转换统一复用 `volume.py`。种子点和几何测量使用毫米，离散标签重采样使用最近邻。

### 成员 2 交给成员 3

首轮建议按一次重建任务输出独立目录，至少包含组织模型、模型清单和质量报告。建议清单记录源分割运行/掩膜版本、`label_id`、文件相对路径、RAS 坐标系、毫米单位、顶点/面片数和空间包围盒。STL 自身没有可靠单位字段，需在清单中明确单位。

模型清单和基础质检已有代码实现，当前字段和失败情况见 [模型契约 v1.1](contracts/mesh_contract.md)。尚未建立独立 JSON Schema；平台应按契约读取相对文件名，并显示未检查项，不能将基础质检通过等同于完整打印验证。

### 成员 3 对接两位算法开发者

服务层传入已校验的输入引用和参数，调用算法并登记结果。数据库读写、上传文件保存和任务状态更新由平台负责；算法模块接收数据并执行计算。长任务通过 Worker 执行，避免阻塞 Web 请求。

API 的请求响应、任务状态和错误码见 [HTTP 契约](contracts/platform-api.md)。空间约定与文件输出以已实现算法为基准，平台统一调用 `run_segmentation` 和 `run_reconstruction`，不维护替代分割或重建算法。

## 共享文件与依赖

`README.md`、`pyproject.toml`、`.gitignore`、`docs/contracts/` 和空间约定是共享内容，修改前先沟通。各成员分别在负责目录维护说明及测试；成员 2、成员 3 将新增依赖整理为对应可选依赖组或服务配置，避免让基础影像命令必须安装全部平台、前端和几何依赖。

`pyproject.toml` 声明影像基础以及 `ai`、`dev`、`reconstruction`、`platform` 可选依赖。前端有 `package.json` 和锁文件，部署提供 Dockerfile、Nginx 与 Compose。启动、已验证范围及未验证的容器部署见平台联调说明。

## Git 协作与阶段验收

本次目录扩展前的检查点为 `7bba496`，目录扩展会单独提交。三人从包含该目录提交的共同版本开始开发；不要直接从尚未包含影像实现的旧 `main` 创建工作分支。

每人使用自己的克隆目录或独立 worktree。建议分支为 `feat/imaging-algorithms`、`feat/reconstruction`、`feat/platform-ui`；不要在同一个工作目录中同时切换三个分支。

```powershell
# 成员 2：先取得包含当前骨架的版本，再在自己的工作目录执行
git switch -c feat/reconstruction

# 成员 3：在自己的工作目录执行
git switch -c feat/platform-ui
```

每次较大改动前先检查并提交当前需要保留的文件；完成开发和适用测试后再提交一次。提交范围尽量限定在本人目录，避免混入其他同学尚未完成的改动；合并时保留并解决双方修改。

首轮共同验收流程为：上传 CT → 分割 → 显示/修正 → 重建 → 查看模型 → 下载 STL。成员 1 提供真实掩膜，成员 2 提供真实模型，成员 3 串联流程；目录存在不计作功能通过。人工编辑完善、多部位分割、中心线和工程格式按后续里程碑推进。
