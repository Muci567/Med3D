# 成员一精度优化记录

所有优化先登记目标、数据用途、模型及比较规则，再运行实验。每次使用独立输出目录；保留失败、负结果及逐病例差值。训练、调参验证和最终测试按患者区分，已用于调参或看过结果的患者不能再称为未接触的最终测试集。

**当前结论（2026-11-03）：001～014 均已完成。微调在反复使用的两例验证上有改善，但额外新病例核验失败，尚未获得可宣称稳定可用的肝肿瘤算法。未替换正式模型，未宣称达到 0.95。** 课程演示采用主流程加如实说明的研究结果；交接入口见 [课程展示与推理交接](member1-optimization-demo.md)。

## 已有基线

2026-11-03：`Dataset008_HepaticVessel` 在固定 MSD 病例 0、45 上，肿瘤 Dice 分别为 0.628089、0.073758，患者宏平均 0.350923。保持原始掩膜与分数不变，不把全肝 Dice 0.945318 当作肿瘤结果。详见 [原始肿瘤记录](experiments/member1-liver-tumour-20261103.json)。

同日完成的头颈基线见 [头颈记录](experiments/member1-headneck-20261103.json)。六类组织各有两患者人工标注评测；喉软骨只有功能推理证据，没有人工真值精度。

## OPT-LIVER-001：专项模型对比

计划：[运行前登记](experiments/optimization/OPT-LIVER-001-plan.json)。状态：**已完成真实 GPU 对比，候选未采用**。原始计划未修改，SHA256 为 `e076d39024c4bfc603f24d4b87b7264c5eb0353377a7b6519469d0d88c6189e6`。

动机：当前肿瘤模型漏检、误检均明显，先比较更专门的 CT 肝病灶模型，再决定是否微调。固定沿用病例 0、45，均作为开发诊断样本，本轮不训练、不按新模型分数挑病例。

基线为 `liver_vessels`／模型 008；候选为 `liver_lesions`／模型 591。两者均使用各自上游的全分辨率流程，同一 GPU、同一原图与人工肿瘤标签 2，保留各自裁剪模型、分辨率和权重哈希。肝病灶的概念更广，候选输出保持实验标签，不改项目肿瘤标签 64。

必须交付：原始计划与哈希、代码副本与版本、数据来源与患者用途、模型和配置、环境及 GPU、完整命令和日志、原始预测、逐例 Dice／IoU／ASSD／HD95、前后差值、错误和采用结论。数据、权重、预测均留服务器，本地仅汇总文字记录。

成功标准在运行前固定：所有配对患者完成评测、平均 Dice 增加且无患者 Dice 下降，可记为“小样本描述性改善”；同时报告距离指标退步。即使满足，也不自动替换正式算法，不宣称严格独立精度或达到 0.95。

### 2026-11-03 实测结果与采用结论

服务器一 RTX 4090 D 在 UTC 01:17:27–01:18:22 完成四次推理及两份评测，全部退出成功，无丢失病例。软件为 TotalSegmentator 2.18.0、Torch 2.6.0、nnUNet 2.8.1；详细环境和权重哈希见 [审计记录](experiments/optimization/OPT-LIVER-001-audit.json)。OMP／BLAS 等线程上限为 4，上游重采样和保存各 1 线程；关闭 nnUNet 编译，未手工改变 TTA 默认值，未额外后处理。

- `liver_0`：Dice **0.628089 → 0.721579**，增加 0.093490；IoU 0.457820 → 0.564430；ASSD 4.184 → 2.568 mm；HD95 18.974 → 5.000 mm。
- `liver_45`：Dice **0.071805 → 0.042769**，下降 0.029036；IoU 0.037240 → 0.021852；ASSD 39.027 → 30.045 mm；HD95 153.489 → 62.133 mm。
- 两患者宏平均 Dice **0.349947 → 0.382174**，增加 0.032227；但病例 45 的重叠指标下降，**未通过预先登记的采用标准**。两例边界距离均减小，也不能抵消该病例的 Dice 退步。

结论：**保留候选用于后续研究，本轮不替换正式肿瘤模型，不修改项目标签 64。** 不能只展示平均分或改善病例；不能声称达到 0.95。本轮是专项预训练管线对比，没有训练新模型，也没有证明候选能够泛化到新患者。

历史 CPU 基线宏平均为 0.350923，本次同机 GPU 重跑为 0.349947；病例 45 由历史 0.073758 变为本次 0.071805。原 CPU 记录保留，本轮前后比较使用本次同机基线。硬件与依赖环境有差异，未单独证明差异原因，不承诺跨环境逐体素一致。

### 尝试、失败与证据位置

准备尝试 v1 在 UTC 00:56:47–01:00:13 失败：服务器访问数据源报网络不可达，两套模型下载超时；未运行推理、没有分数。v2 在 UTC 01:07:35–01:12:33 通过仅本任务使用的 SSH 临时下载代理完成，数据与模型直接写入服务器，逐文件／权重哈希核对通过。两次准备记录均保留，不用成功记录覆盖失败。另建的既有本地病例中继未使用，已与下载代理一并关闭。

运行中共享环境的可选 `bottleneck` 扩展出现 NumPy 1.x／2.x ABI 导入报错文本；四个推理子进程最终均退出 0、产生有效原始空间掩膜并通过评测。完整原始日志保留，本轮没有在比较中途改动软件包。服务器二私有完整 AI 环境仍未验证，最近安装因 `numexpr` 构建失败中止；本轮未使用服务器二，也未改共享基础环境。

可以随代码交付的记录包括 [机器原始结果](experiments/optimization/OPT-LIVER-001-result.json)、[逐病例前后 CSV](experiments/optimization/OPT-LIVER-001-comparison.csv) 和 [审计及文件哈希](experiments/optimization/OPT-LIVER-001-audit.json)。服务器代码目录无 Git 元数据，因此审计另记本地基础提交、实际代码逐文件 SHA256 和上传包哈希；已核对服务器实验代码与本地源码一致，不能仅用基础提交声称它包含新增文件。

完整证据在 `teacher-server:/home/ma/med3d-member1/results/opt-liver-001-comparison-v1`，包含计划、代码快照、追加事件、日志、原始上游／二值预测、标签、环境、模型哈希和评测。准备目录分别为 `opt-liver-001-preparation-v1`、`opt-liver-001-preparation-v2`。新数据、权重和预测掩膜均留服务器；本地仅取回 41 份文字证据，位于忽略提交的 `outputs/opt-liver-001-comparison-v1-evidence`。

验证：本地全套 **250 项测试通过**，73 条上游弃用警告；服务器新增记录／对比／标签适配测试 **11 项通过**。测试通过说明记录及算法接口行为受检查，不能当作分割精度证据。

## OPT-LIVER-002：推理与融合优化（未采用）

按 [运行前计划](experiments/optimization/OPT-LIVER-002-plan.json)，固定比较 20 个候选：008／591 的默认、镜像 TTA、概率重采样和两者组合，各自原始输出及 AI 肝脏范围约束，再加原始两模型的并集／交集。肝脏范围来自模型 297，不使用人工肝脏标签，也未按人工结果调边界或删除小结构。

没有候选通过两例开发病例均不退步且平均增益至少 0.02 的门槛，因此没有选择方案，**八例确认肿瘤评测没有启动**。病例 0 的 008 TTA Dice 提高到 0.668303，但病例 45 变成空预测，Dice=0，不能只展示前者。简单肝脏范围约束使病例 45 略升，却损失病例 0 的部分真实肿瘤。结果见 [全部候选](experiments/optimization/OPT-LIVER-002-development-comparisons.json)、[原始结果](experiments/optimization/OPT-LIVER-002-result.json)、[审计](experiments/optimization/OPT-LIVER-002-audit.json)。

原始病例 45 的 image／label 均为 identity affine、1 mm spacing、qform／sform code 2；病例 0 为 0.703125×0.703125×5 mm。病例 45 的解剖比例可疑，但**未证明头信息错误**，也没有原始 DICOM 可用于校正；没有猜测间距或按分数改头信息。历史距离指标仍仅代表源文件声明的物理空间。

尝试 v1 因程序没有创建清单父目录而失败，已保留；v2 创建目录后重新运行，并新增 Linux 完整实验流程回归测试。v2 的三个原始候选遇到短暂 GPU 空闲检查失败，其后对应约束候选的神经推理成功，但原评测错误未覆盖。最终代码增加有界等待，让上一次子进程退出后的 GPU 利用率计数有时间稳定；持续占用时仍失败，不停止其他人的作业。

## OPT-LIVER-003：六患者全网络微调（改善但未达门槛）

[计划](experiments/optimization/OPT-LIVER-003-plan.json)在训练前登记。训练患者为 54、77、53、72、31、75；验证患者固定为 63、66；已看过的诊断患者 0、45 不参与训练。预训练模型 591 原本预测更广的肝病灶，本次监督目标明确改为人工 MSD 肿瘤标签 2，不能把正常肝标签 1 当作肿瘤或血管真值。

采用原 nnUNet 预处理、AI 肝脏裁剪加 20 mm，400 步、AdamW 1e-4、Dice+CE、随机种子 20261103。验证使用原始全图标注，裁剪外肿瘤仍算漏检。检查点只按验证 63／66 的宏平均 Dice 选择，先保存选择文件，再评测 0／45。没有把训练损失或诊断分数当成检查点选择指标。

同一管线的原权重验证 Dice 为 **0.235434／0.654787**，平均 **0.445111**。第 100 步为最佳，达到 **0.452972／0.740013**，平均 **0.596493**；第 200／300／400 步平均分别为 0.495557／0.457474／0.479633，已记录过拟合，未用最后权重冒充最佳权重。未达到预登记的平均 ≥0.65、单例 ≥0.50 门槛，因此未采用。

重叠改善也伴随边界问题：患者 66 的 HD95 从 5.000 增至 44.112 mm，患者 63 从 44.136 增至 56.623 mm。已知诊断 0／45 的最佳检查点 Dice 为 0.705112／0.051616，病例 45 仍明显不足，不称稳定全患者算法。完整 [结果](experiments/optimization/OPT-LIVER-003-result.json)、[400 步训练曲线](experiments/optimization/OPT-LIVER-003-training-curve.csv)、[检查点选择](experiments/optimization/OPT-LIVER-003-selected-checkpoint.json)、[审计](experiments/optimization/OPT-LIVER-003-audit.json)均保留。

## OPT-LIVER-004：微调后的解剖约束（未采用）

固定使用 003 第 100 步权重，按 [计划](experiments/optimization/OPT-LIVER-004-plan.json)比较五种操作：原掩膜、AI 肝脏加 3／6 mm 的体素约束、保留接触 AI 肝脏加 0／3 mm 范围的完整 26 邻域连通分量。后者保留结构伸出肝脏的部分，不按体积删小肿瘤。

这些操作没有改善较弱的患者 63；3 mm 体素约束反而使患者 66 由 0.740013 降至 0.730847。没有方案通过原门槛，没有启动新的诊断选模。见 [完整结果](experiments/optimization/OPT-LIVER-004-result.json)与 [审计](experiments/optimization/OPT-LIVER-004-audit.json)。

## OPT-LIVER-005：冻结编码器、提高小肿瘤权重（未采用）

按 [计划](experiments/optimization/OPT-LIVER-005-plan.json)从 003 最佳权重开始，仅训练解码器与分割头，编码器排除在优化器外；学习率 3e-5，前景 CE 权重 5，前景采样 0.75，600 步，沿用相同患者划分。

最佳仍在新一轮第 100 步，验证 Dice **0.465023／0.739720**、平均 **0.602372**。相较父权重，弱例略升，但另一例略降，平均增益仅 0.005879，未达预登记门槛。没有把“最好平均 0.60”写成稳定达标。见 [结果](experiments/optimization/OPT-LIVER-005-result.json)、[训练曲线](experiments/optimization/OPT-LIVER-005-training-curve.csv)、[检查点](experiments/optimization/OPT-LIVER-005-selected-checkpoint.json)、[审计](experiments/optimization/OPT-LIVER-005-audit.json)。

## OPT-LIVER-006：扩充训练与固定新病例确认

状态：已按 [登记计划](experiments/optimization/OPT-LIVER-006-plan.json)完成训练与确认，**未通过原门槛，未替换正式模型**。

保留较弱的验证 63／66，不换病例提高分数。从此前已完整建立的 TAR 索引中，按压缩 CT 大小选择原十例后的八例：74、41、42、37、46、71 用于新增训练，44、1 用于冻结检查点后的确认。选择不依赖肿瘤预测分数。新增来源清单为 `scripts/liver_adaptation_sources.json`；首次下载严格检查固定 TAR 头、HTTP 范围、大小及 gzip CRC，随后固定逐文件 SHA256，在训练开始前把最终来源清单的哈希写入有效计划。

训练共 12 患者，验证仍为 2 患者，诊断 0／45 单列，确认另为 2 患者。原始预训练患者重合未知，验证集还被反复用于开发；即使确认有改善，也只能称课程展示中的小样本确认，不能称严格独立最终测试或临床验证。

最佳为第 100 步：验证 63／66 分别 **0.507137／0.698778**，平均 **0.602957**；同管线原权重平均 0.445111。随后 200／400／600／800／1000 步平均分别为 0.602380／0.596967／0.515767／0.572113／0.587354，未把最终权重当成最好权重。

检查点冻结后，确认 44／1 由原权重 **0.634622／0.746344** 变为 **0.721236／0.710393**；平均虽由 0.690483 升至 0.715814，病例 1 退步，且病例 44 的 HD95 由 15.906 增至 56.515 mm。因此验证平均门槛和确认逐例不退步门槛均未通过。已知 0／45 分别为 0.715512／0.063232，45 的失败继续保留。

见 [完整结果](experiments/optimization/OPT-LIVER-006-result.json)、[1000 步曲线](experiments/optimization/OPT-LIVER-006-training-curve.csv)、[冻结检查点](experiments/optimization/OPT-LIVER-006-selected-checkpoint.json)、[验证后的来源 SHA256 清单](experiments/optimization/OPT-LIVER-006-verified-sources.json)及 [审计](experiments/optimization/OPT-LIVER-006-audit.json)。新增影像、标注、概率、掩膜和权重均留服务器。

## OPT-LIVER-007：固定权重的概率阈值校准（未采用）

按 [计划](experiments/optimization/OPT-LIVER-007-plan.json)固定 006 第 100 步权重，只比较 11 个预先规定的前景概率阈值 0.05～0.95。先按原 nnUNet 计划将 logits 还原至源 ROI，再 softmax、阈值化并恢复全图，未改变 spacing，未用人工标注裁剪或修改预测。验证 63／66 只用于开发选阈值；已打开的 0／45／44／1 作为诊断，不能重新称未见确认集。

最高平均来自阈值 0.05：**0.520570／0.706353**，平均 **0.613461**，仍未达到 0.65。边界同时退步，患者 66 的 HD95 由父权重 5.083 增至 44.129 mm。因此未采用低阈值，未下载计划中的新确认 35／73，也未据此宣布达标。全部阈值、逐例边界指标及诊断见 [结果](experiments/optimization/OPT-LIVER-007-result.json)。

v1 因已知 45 的重算 argmax 与父实验相差 5 个临界体素，被严格复现检查中止，保留 [失败记录](experiments/optimization/OPT-LIVER-007-v1-failure.json)。直接在 CUDA 构造 nnUNet 会开启 cuDNN benchmark；v2 恢复父实验的 CPU 构造再转 GPU 流程后，六例 argmax 均逐体素一致。重试没有更换权重、阈值网格或患者；见 [审计](experiments/optimization/OPT-LIVER-007-audit.json)。

## OPT-LIVER-008：恢复原训练上下文、保守微调

已先 [登记计划](experiments/optimization/OPT-LIVER-008-plan.json)再启动。原模型推理影像块为 96×160×160，前几轮训练块较小；本轮恢复原块大小、学习率降为 1e-5、保留翻转但取消强 z 缩放，从原 591 权重重新训练 400 步。仍保留原 12 训练／2 验证的划分，检查 0／25／50／100／200／400 步。多项改变均明确记录，不称为单因素因果消融。

已完成，最佳第 200 步验证 **0.409867／0.700914**，平均 **0.555390**；第 400 步反而降至平均 0.503830。没有超过 006，也未达到原门槛。诊断 0／45 为 0.718931／0.093670，45 仍不可用。保留 [结果](experiments/optimization/OPT-LIVER-008-result.json)、[训练曲线](experiments/optimization/OPT-LIVER-008-training-curve.csv)、[检查点](experiments/optimization/OPT-LIVER-008-selected-checkpoint.json)与 [审计](experiments/optimization/OPT-LIVER-008-audit.json)。

## OPT-LIVER-009：镜像增强与固定模型平均（未采用）

按 [计划](experiments/optimization/OPT-LIVER-009-plan.json)固定 003／006 最佳权重，比较原推理、允许轴上的镜像增强、三种固定概率平均，共 7 个模型方案 × 4 个阈值。所有预测恢复原空间，在原空间对概率做算术平均，再阈值化。只根据 63／66 选方案，之后才打开诊断分数。

没有通过原门槛。最优合格候选仍是 006 原推理加阈值 0.1，平均 **0.609683**（0.512450／0.706917），低于 007 的开发最优值，边界误差也退步。006 镜像增强在阈值 0.5 时使 63 从 0.507137 降至 0.2693 左右，虽然另一例略有改善，也不能称稳定收益。未因此增加新确认病例或采用增强。

完整 28 组比较、四例诊断及负结果见 [结果](experiments/optimization/OPT-LIVER-009-result.json)、[冻结选择](experiments/optimization/OPT-LIVER-009-selected-ensemble.json)与 [审计](experiments/optimization/OPT-LIVER-009-audit.json)。

## OPT-LIVER-010：只用训练标注体积调整患者抽样

已先 [登记计划](experiments/optimization/OPT-LIVER-010-plan.json)。训练病例的肿瘤前景量差异明显（例如 42 为 2894 个预处理体素、71 为 393070 个），41 的训练肿瘤前景为 0。阴性例保留，未擅自删除。采用 25% 均匀抽样加 75% 正例肿瘤体积平方根倒数权重；所有计数仅来自 12 个训练病例，没有根据验证分数或人工验证标注设置患者权重。其余沿用 006，从原 591 权重重新训练 600 步。

已完成，最佳第 200 步为 **0.497966／0.711343**，平均 **0.604654**；较弱病例仍未达到单例 0.5，平均也未达 0.65，未采用。第 100／400／600 步平均为 0.602420／0.557090／0.564546，继续记录过拟合。诊断 0／45 为 0.691894／0.066189。见 [结果](experiments/optimization/OPT-LIVER-010-result.json)、[训练曲线](experiments/optimization/OPT-LIVER-010-training-curve.csv)、[检查点](experiments/optimization/OPT-LIVER-010-selected-checkpoint.json)及 [审计](experiments/optimization/OPT-LIVER-010-audit.json)。

## OPT-LIVER-011～013：边界、原模型平均及置信度组件试验（均未采用）

011 按 [计划](experiments/optimization/OPT-LIVER-011-plan.json)，固定 006 原掩膜，比较填洞、物理半径 0.75～2 mm 的膨胀／闭运算等 11 种操作。尊重源 spacing，以毫米球在原网格采样；没有猜 spacing 或按体积删小结构。0.75／1 mm 膨胀得到 **0.525326／0.737234**，平均 **0.631280**，仍未通过原门槛。原始全图真值全部位于 AI ROI 内，因此本轮弱例不是裁剪漏掉真值所致。26 邻域真值组件仅用于错误分析，不能称临床病灶数。完整 [结果](experiments/optimization/OPT-LIVER-011-result.json)与 [审计](experiments/optimization/OPT-LIVER-011-audit.json)保留。

012 按 [计划](experiments/optimization/OPT-LIVER-012-plan.json)，对 003／006 的原推理概率等权平均，比较 3 个阈值与是否进行原网格 0.75 mm 膨胀。验证概率从 009 已保存数组复用并严格核对 SHA256，没有重算或变更原图。最高平均 **0.633300**（0.514327／0.752274），仍未通过门槛；患者 66 的 HD95 为 44.186 mm，比 006 原掩膜的 5.083 mm 更差。见 [结果](experiments/optimization/OPT-LIVER-012-result.json)与 [审计](experiments/optimization/OPT-LIVER-012-audit.json)。

013 按 [计划](experiments/optimization/OPT-LIVER-013-plan.json)，固定 006 概率和阈值 0.5，按完整 26 邻域预测组件的平均模型置信度筛选，再比较原始／0.75 mm 膨胀。6 个置信度门槛固定为 0／0.6／0.8／0.9／0.95／0.99，没有按组件体积删除，也没有用真值决定保留哪个组件。最高平均 **0.637299**（0.532649／0.741950），仍未达到 0.65；HD95 为 54.087／44.256 mm，不能只凭重叠分数提升而采用。门槛 0.99 导致两例空预测，Dice 均为 0，完整保留这项失败，未从均值中移除。见 [结果](experiments/optimization/OPT-LIVER-013-result.json)与 [审计](experiments/optimization/OPT-LIVER-013-audit.json)。

这些有限开发方案已呈平台期，停止继续针对同两例扩大参数搜索。额外核验另开 014，保持各轮预登记门槛和所有未通过结论不变。

## OPT-LIVER-014：停止调参后的固定模型额外核验

先 [登记](experiments/optimization/OPT-LIVER-014-plan.json)后下载。固定 006 第 100 步的原始二分类输出，不用 013 数值最高却边界更差的后处理；对照同一管线的原权重第 0 步。患者 35／73 为此前完整 TAR 索引中前 18 例之后、按压缩影像大小排序的下一对，已在 007 中提前写明；本工作流此前未下载、评分或用于训练／调参。来源清单 `scripts/liver_confirmation_sources.json`、新数据仍直接保留服务器。

这轮额外核验不更改原验证平均 ≥0.65 的门槛，也不会使 003～013 的未通过状态变为通过。即使新两例改善，也只能作为固定原型的小样本额外证据；预训练患者重合未知。

已完成，四次推理均成功，无缺失、无运行错误。患者 35 的 Dice **0.000000→0.010327**，患者 73 **0.506256→0.270710**；额外核验不通过。患者 35 的 HD95 由 111.467 增至 119.554 mm，患者 73 的 ASSD 由 19.043 增至 28.798 mm。两例验证上的改善没有稳定推广到这组新病例，不能据此交付为稳定肿瘤分割。未根据核验结果再调参、换病例或修改检查点。保留 [结果](experiments/optimization/OPT-LIVER-014-result.json)、[校验后的来源](experiments/optimization/OPT-LIVER-014-verified-sources.json)及 [审计](experiments/optimization/OPT-LIVER-014-audit.json)。

补查 MONAI 所列 MSD S3 原始归档：35／45 的 identity affine 和 1×1×1 mm 头信息在该来源也存在，73 为非 identity、0.95117×0.95117×4 mm。三者固定 TAR 成员头、大小及前 65536 个压缩字节 SHA256 均与服务器文件一致。只读取头部，未声称验证整个 28.9 GB 归档 MD5；也没有因此证明 identity 头信息必然错误或确定其真实扫描间距。保持源空间，不猜 5 mm，不把数据几何不确定性当作已证实根因。见 [源空间核查](experiments/optimization/OPT-LIVER-source-geometry-audit.json)。

## 推理交接和代码验证

`scripts.predict_tuned_liver` 不接收人工标注，按已冻结检查点 SHA256 推理，输出原空间 `mask.nii.gz`、实验标签说明、质量说明与输入／权重哈希。真实服务器验收对患者 63 从原始 CT 重新运行 AI 肝脏裁剪和肿瘤推理，与 006 对应掩膜网格一致、差异体素 0、掩膜 SHA256 相同。功能可运行与精度可用分别记录，不能把复现一致视为精度达标。

本地最终全套 **274 通过、1 跳过**；跳过项是只能在 Linux 执行的完整实验流程。服务器一最终专项检查 **36 通过**，包含该 Linux 流程。验证详情及推理验收见 [检查记录](experiments/optimization/optimization-validation-20261103.json)。代码测试不是算法精度证据。临时下载中继已关闭，本轮训练和核验任务已结束；新影像、掩膜、概率和权重均留服务器，本地仅取回文字证据。

## 后续微调的记录要求

若模型对比仍不足，微调另开实验编号，先登记患者划分、标注范围、预训练权重、随机种子、训练轮数、学习率、损失函数、采样和模型选择规则。保存最佳与最终检查点、逐轮训练／验证曲线、失败原因和最终测试结果。最终测试集只用于最终验证，不参与调参或选择检查点。

微调已实际执行并留下完整记录，但**稳定达标及独立测试尚未完成**。病例 0、45 已用于模型比较，只能继续作为开发诊断样本；不能把这两例或用于挑选参数的患者写成未接触的最终测试集。视神经和软骨的独立精度问题继续单列，不因肝模型优化而标记解决。

复现本轮时先准备完整资源，在服务器代码目录运行下列命令，并使用一个不存在的新结果目录：

```bash
python -m scripts.compare_liver_models \
  --workspace /home/ma/med3d-member1 \
  --output /home/ma/med3d-member1/results/NEW-OPT-LIVER-001 \
  --gpu 0 --plan docs/experiments/optimization/OPT-LIVER-001-plan.json
```

记录组件 `backend.experiment_log.ExperimentLog` 为新优化提供同样的计划、代码快照、环境、追加事件及独占创建结果机制。已有目录拒绝复用、计划变化拒绝继续、失败与负结果保留；这属于程序的防误覆盖机制，不声称能防止外部人为篡改。

## 2026-11-03：转入功能与交接优化

按用户要求，本次暂不扩大精度投入，没有启动新训练、推理、调参或真实数据下载。补齐多边形修正的 HTTP／网页入口、整批保存前校验、逐笔错误定位和删除、任务成功前保留草稿，以及共享58类标签的中文分类展示。回归中发现斜向／反射 NIfTI affine 存储误差导致圈选边界漏体素，已修复并保留亚体素轮廓行为。

后端282通过、1跳过，前端构建及真实浏览器流程验收通过；这些是功能证据，不改变001～014的精度结论。演示步骤、使用边界和原始验收材料位置见 [修正演示说明](member1-edit-demo.md)及 [验收记录](experiments/member1-edit-integration-20261103.json)。专项研究输出与平台标准契约的适配仍待后续完成，未将研究模型发布成正式网页功能。

同日续交付已完成上述格式适配：统一研究肿瘤四件套、旧结果哈希核验转换、研究身份贯穿编辑／恢复／重建报告，并补充只创建隔离工作目录的导入脚本。服务器患者73旧预测的内容哈希在转换前后相同，擦除1体素并恢复后也与原版相同；未重新推理。真实MSD患者0从已记录肝肾AI结果出发，浏览器圈选擦除左肾9体素后保存、重建、显示、导出截图报告并恢复全部通过，肝脏与右肾逐体素不变。后端最终290通过、1跳过。初次全量回归发现新增显示字段改变了旧版目标字典的结构，已改为只延续父版本已有的显示字段，保持旧结果兼容；精度结论均未变。完整证据见[标准输出与真实病例验收](member1-handoff-real-acceptance.md)。
