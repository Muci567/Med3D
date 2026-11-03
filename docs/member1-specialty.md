# 成员一：专项 AI 与逐组织人工标注评测

本次扩展限定为 **CT/HU 的视神经、喉部两种软骨、肝肿瘤**。使用真实预训练模型，不以阈值、脊髓、全肝覆盖或器官名称代替专项 AI。通用 `organs-ai` 的原 58 个标签保持不变，专项通过单独命令调用。

## 支持范围

- `head_glands_cavities`：左／右视神经，项目标签 59／60；左／右腮腺 65／66；左／右颌下腺 67／68。**视神经不代表周围神经、臂丛或全身神经。**
- `headneck_bones_vessels`：甲状软骨 61、环状软骨 62；左／右颈内动脉 69／70。**喉软骨不代表膝关节软骨或半月板。**
- `liver_vessels`：肝内血管 63、肝肿瘤 64。**仅针对肝肿瘤，不是通用肿瘤检测、良恶性诊断或癌种判断。**

包固定 `TotalSegmentator==2.18.0`，上述三个任务在该版本官方说明中列为 Apache-2.0 开放任务。模型 ID 分别为 775、776、008，另使用 298 进行粗分割裁剪。保持上游各任务预处理与全分辨率设置，不接受 MR／超声／归一化数组，不回退到阈值法。

## 运行与交付接口

先在配置了两台 SSH 主机别名的客户端运行 `python -m scripts.probe_member1_servers`。然后在安装项目及 `ai` 依赖的选定服务器代码目录运行，路径替换为实际所在位置：

```bash
python -m scripts.prepare_member1_specialty --workspace /home/ma/med3d-member1
python -m backend specialty-targets
python -m backend specialty-segment /server/headneck.nrrd \
  --task head_glands_cavities --targets optic_nerve_left optic_nerve_right \
  --model-cache /home/ma/med3d-member1/models/totalsegmentator \
  --device gpu --output /server/results/NEW-RUN
```

`backend.specialty.run_specialty` 是对应 Python 接口。输出沿用成员间交接格式：`mask.nii.gz`、`label.json`、`quality.json`、`run.json`。掩膜在原始空间，使用原图 affine 与毫米单位；输出记录输入、掩膜、字典及实际权重 SHA256、标签映射、设备和依赖版本。已有结果不覆盖，原始影像不修改。

若服务器直接访问公开下载站较慢，可在客户端运行 `scripts.relay_member1_specialty`，显式指定 SSH 主机、服务器工作目录和私有 Python 路径。它仅在内存接收公开数据并通过 SSH 写到服务器，不在客户端落盘影像／标注／权重；传输两端 SHA256 一致后发布服务器文件。权重仍验证 ZIP CRC，原有服务器文件哈希不符时拒绝覆盖。数据许可和用途要求不因传输方式改变。

专项结果可交给原有 `validate_mask_edit`／`run_mask_edit`、逐标签重建和导出模块。允许保留全空预测用于评测，`empty_result=true` 明确标记，**不等于没有病灶**。缺失标签重建仍应拒绝。

成员三尚需将新命令／Python 接口接入 HTTP 参数、任务队列、标签选择和页面说明；本次没有把网页按钮显示视为完成。前端不得把 58 类通用 CT 和 12 类专项混成同一个模型，也不得给不存在的目标显示已验证精度。

## 人工标注与评测规则

HaN-Seg v1.0：DOI `10.5281/zenodo.7442914`，42 位患者的匿名 CT／MR 与专家整理的 30 类 CT 标注。固定选患者 01、02，在运行前确定，不按结果分数挑选。只下载选定 CT、左右视神经／腮腺／颌下腺人工标注和许可文件，不下载 MR 或整个 4.9 GB 包。来源为 Zenodo 官方记录，按 ZIP 范围下载并校验 CRC、大小和逐文件 SHA256；没有完整下载时，整包 MD5 仅记为上游公布值。

数据许可为 **CC-BY-NC-ND-4.0**，引用 Podobnik et al., *Medical Physics*, 2023, DOI `10.1002/mp.16197`。原始和转换后的影像／标注都留在服务器，不随代码发布。该数据集没有本次甲状软骨／环状软骨的匹配人工标签，因此这两类只能记录功能运行结果，不能报告人工真值 Dice。甲状腺、喉腔和环咽肌均不能冒充软骨真值；颈动脉总标注也不冒充颈内动脉标注。

肝肿瘤：复用已预选的 MSD Task03 Liver 病例 0、45，数据 CC-BY-SA-4.0，固定镜像、TAR 偏移和 SHA256 见 `scripts/liver_validation_sources.json`。预测 64 **仅对照人工标签 2**；正常肝标签 1 不计入肿瘤精度。该模型为 Dataset008_HepaticVessel。不同数据集名称不足以证明患者无重合，故暂记训练重叠未知。

本次评测代码、清单和结果与推理分开。**“独立执行评测”与“数据已证明独立留出”是两件事。** 在无法核对预训练模型患者清单／官方划分前，所有分数只称“人工标注小样本描述性验证”，不称独立留出精度，不宣称达到 0.95。

```bash
python -m scripts.run_member1_specialty \
  --workspace /home/ma/med3d-member1 --gpu 0 \
  --output /home/ma/med3d-member1/results/NEW-STUDY
python -m backend cohort-evaluate /server/manifest.json --output /server/NEW-EVALUATION
```

`run_member1_specialty` 在开始时再检查 GPU 空闲度和显存，按 GPU UUID 绑定设备；数据和权重准备完成后才进行推理。它逐病例、逐模型执行，保存代码快照、设备、来源哈希、失败与运行状态。模型失败时保留记录，缺失预测会进入评测错误数，不把成功子集当成完整队列。可用 `--tracks head-glands cartilage` 仅执行头颈实验。

准备器现支持 `--assets han-data model-775 model-776` 选择缺失资源、`--asset-workers`／`--download-workers` 限制并发，并记录逐资源成功或失败。默认也准备裁剪模型 298。HaN-Seg 的已校验 ZIP 范围块保存在服务器数据目录的 `.zip-ranges`，中断后复用；模型分块同样保留。大小／CRC／SHA256 不符时拒绝发布，不以部分文件启动推理。

可用一个入口连接准备和实验：`python -m scripts.execute_member1_specialty --workspace /server/med3d-member1 --output /server/med3d-member1/results/NEW-STUDY --gpu 0 --tracks head-glands cartilage`。准备失败时不会启动推理，失败原因保存在结果目录旁的 `NEW-STUDY-execution.json`；准备成功后才重新检查 GPU。已有实验名拒绝覆盖，重新尝试须使用新实验名，已校验下载块仍可复用。

`cohort-evaluate` 使用版本 `2.0` 清单，要求每个目标明确预测标签、人工标签和解剖定义，每个病例有独立患者 ID、原图、预测与各目标人工标注路径。拒绝重复患者 ID、重复原图内容、预测文件自作真值、自动预测冒充人工标注的声明及缺少依据的留出声明；这些检查不能替代人工审计数据来源。原图／预测／人工标注必须同网格，不隐式配准。

输出 `report.json`／`cases.csv`：每患者每组织的 Dice、IoU、ASSD、HD95（毫米），分别按组织做患者宏平均，同时保留空真值、空预测、错误及每项指标实际分母。双空结果不记 Dice=1；单空 Dice=0，距离指标为空，不隐去失败。不同组织不能当成额外患者扩大样本量。

## 验证记录

2026-11-03 已完成两例真实肝肿瘤推理及人工标注评测。固定病例 `liver_0` 的 Dice 为 **0.628089**、IoU 0.457820、ASSD 4.184 mm、HD95 18.974 mm；`liver_45` 的 Dice 为 **0.073758**、IoU 0.038291、ASSD 38.988 mm、HD95 153.487 mm。两患者宏平均 Dice **0.350923**，**精度不足，不能宣传为稳定肿瘤分割或达到 0.95**。这与此前全肝平均 Dice 0.945318 是不同组织、不同评测，不能互相替代。

错误分析保持原始预测不变：`liver_0` 有 1066 个漏检体素、740 个误检体素，体素召回率 58.86%；`liver_45` 有 4280 个漏检体素、2225 个误检体素，召回率仅 5.71%，其中 753 个预测体素在人工全肝范围外。说明当前模型在这些病例上的漏检／误检均明显；这些数值不能确定具体临床原因，仍需核查影像域、训练覆盖和模型适用性。26 邻域连通分量只用于定位问题，不能解释为临床病灶数量，未按分数挑病例或删除结构。

本次 CPU 实验复用本地原有两例数据，**没有新增本地影像数据集**；新增 008 权重在忽略提交的模型缓存中。运行环境为 TotalSegmentator 2.18.0、nnUNet 2.8.1、Torch 2.13.0，CPU 2 线程、上游全分辨率设置、关闭 Torch 编译；每患者独立进程释放内存。完整运行目录为 `outputs/member1-liver-tumour-cpu-20261103`，包括掩膜、标签、权重与输入哈希、逐例日志、人工标注清单、`evaluation/report.json`、`cases.csv`，以及 `diagnostics-v2/tumour-reference-comparison.png`。可提交的数值及审计哈希见 [肝肿瘤实测记录](experiments/member1-liver-tumour-20261103.json)。

复现使用已核对来源 SHA256 的既有数据及新输出目录：

```bash
python -m scripts.run_liver_tumour_validation \
  --data-root data/msd_liver --model-cache models/totalsegmentator \
  --device cpu --threads 2 --output outputs/NEW-TUMOUR-STUDY
python -m scripts.analyse_tumour_validation outputs/NEW-TUMOUR-STUDY \
  --output outputs/NEW-TUMOUR-DIAGNOSTICS
```

2026-11-03 头颈实验也已完成，位于服务器一 `/home/ma/med3d-member1/results/headneck-20261103-v2`。固定患者 01、02 的四次专项 GPU 推理全部成功，随后完成六种组织的 12 条人工标注评测，无缺失或错误。每种组织的两患者宏平均 Dice 为：

- 左／右视神经：**0.482266／0.573085**。
- 左／右腮腺：**0.637375／0.527299**。
- 左／右颌下腺：**0.830500／0.813418**。

这些新组织的分数仍未达到 0.95。12 条记录只有 **2 位患者**，不能说成 12 例。逐病例 Dice、IoU、ASSD、HD95、来源文件与权重哈希、完整代码快照见 [头颈实测记录](experiments/member1-headneck-20261103.json)。训练患者排除关系仍未证实，保留小样本描述性验证的定位。

甲状软骨、环状软骨在两例 CT 上均生成了非空原始空间掩膜，标签 61／62，算法运行和交接格式已验证。**由于这组数据没有对应人工软骨标注，软骨 Dice 仍为空，不能把非空掩膜视为精度达标。**

服务器环境为 RTX 4090 D、Torch 2.6.0+cu124、CUDA 12.4，运行前重新确认 GPU 空闲并按 UUID 绑定。新 CT、人工标注、预测掩膜及模型权重全部保留在服务器；本地仅取回 JSON／CSV 审计记录，存于 `outputs/member1-headneck-20261103-v2-evidence`。服务器二代码已完整校验，备用 AI 私有环境的最近安装因 `numexpr` 构建失败中止，完整 AI 推理仍未验证；本轮完成的头颈实验使用服务器一。

**全量代码测试 239 项通过**。新增测试覆盖断流后的分块复用、仅预取选定文件的范围块、损坏拒绝、中断重启不丢失标注来源记录，以及准备失败禁止启动推理并保留失败记录。

服务器二另建 `.venv-corecheck`，在 Python 3.10.14、NumPy 1.26.4、SciPy 1.15.3 下完成项目安装及 **17 项核心评测／下载／实验控制测试**。因此 Python 最低版本调整为 3.10 有核心运行证据；这不代表服务器二的完整 AI 环境已完成验证，也不等于在 Python 3.10 下重跑了全部 239 项测试。没有修改共享基础 Python 环境。

代码测试和服务器实际实验分开记录。本次总体状态见 [专项实验状态](experiments/member1-specialty-20261103.json)，肿瘤与头颈分别保留独立运行记录。已完成本次限定任务的真实推理与可用真值评测，**精度改进及严格独立留出验证尚未完成**；网页接入仍由成员三完成。

仍需后续完成的更大范围：已核验训练排除关系的患者留出集、更大的多中心队列、匹配的软骨人工标注，以及周围神经／关节软骨／其他器官肿瘤的专项模型。不能把本次范围写成这些能力已经全部完成。

## 精度优化后续记录

2026-11-03 已完成 OPT-LIVER-001 同机 GPU 模型对比。两患者平均 Dice 由 0.349947 增至 0.382174，但病例 45 的 Dice 由 0.071805 降至 0.042769，不符合运行前登记的采用标准；本轮不替换正式肿瘤模型，肝病灶实验标签与项目肿瘤标签 64 保持区分。边界距离、逐例结果、准备失败、代码及权重哈希见 [成员一优化日志](member1-optimization-log.md)。

新增记录与比较测试后，本地全套测试为 **250 项通过**；服务器专项记录测试 11 项通过。此前 239 项是上一轮的历史检查数，均不作为精度证据。

后续 OPT-LIVER-002～014 也已完成：包含真实监督微调、十二例训练扩充、阈值／边界／模型平均等有限试验，以及停止调参后的新病例核验。原权重在开发验证 63／66 的平均 Dice 为 0.445111，006 微调后为 0.602957，两例都改善；后处理开发最优 0.637299 仍未通过原门槛，且边界指标有退步。额外新病例 35／73 为 0.000000／0.506256→0.010327／0.270710，说明改善未稳定推广，**不能把微调已运行写成精度问题已解决**。

新增数据、权重、概率和掩膜均留服务器，本地只保存文字证据。独立推理入口及原空间输出已通过真实逐体素复现验收，实验标签 1 与正式肿瘤标签 64 区分；没有自动部署或替换正式模型。交接命令、课堂表述、病例失败与待办见 [课程展示交接](member1-optimization-demo.md)。本地最终全套 **274 通过、1 跳过**，服务器最终专项检查 **36 通过**；测试通过不等于分割精度达标。严格独立留出验证、神经精度和软骨匹配人工真值仍未解决。
