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

`run_member1_specialty` 在开始时再检查 GPU 空闲度和显存，按 GPU UUID 绑定设备；数据和权重准备完成后才进行推理。它逐病例、逐模型执行，保存代码快照、设备、来源哈希、失败与运行状态。模型失败时保留记录，缺失预测会进入评测错误数，不把成功子集当成完整队列。

`cohort-evaluate` 使用版本 `2.0` 清单，要求每个目标明确预测标签、人工标签和解剖定义，每个病例有独立患者 ID、原图、预测与各目标人工标注路径。拒绝重复患者 ID、重复原图内容、预测文件自作真值、自动预测冒充人工标注的声明及缺少依据的留出声明；这些检查不能替代人工审计数据来源。原图／预测／人工标注必须同网格，不隐式配准。

输出 `report.json`／`cases.csv`：每患者每组织的 Dice、IoU、ASSD、HD95（毫米），分别按组织做患者宏平均，同时保留空真值、空预测、错误及每项指标实际分母。双空结果不记 Dice=1；单空 Dice=0，距离指标为空，不隐去失败。不同组织不能当成额外患者扩大样本量。

## 验证记录

当前状态：专项算法适配和人工标注评测工具已经实现，**全量代码测试 234 项通过**。专项真实推理及人工标注分数尚未完成：准备过程中服务器 SSH 反复重置／超时，公开下载也出现超时、断流和限流，完整的专项权重与选定影像尚未校验齐备。没有把部分下载当作可运行交付，也没有填写不存在的分数。

代码测试和服务器实际实验分开记录。本次状态与来源见 [专项实验状态](experiments/member1-specialty-20261103.json)。后续真实实验结果、环境、模型／影像哈希和未解决项应写入独立的成功运行记录；尚未生成的分数不填写。

仍需后续完成的更大范围：已核验训练排除关系的患者留出集、更大的多中心队列、匹配的软骨人工标注，以及周围神经／关节软骨／其他器官肿瘤的专项模型。不能把本次范围写成这些能力已经全部完成。
