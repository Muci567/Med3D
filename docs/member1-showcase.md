# 成员一阶段交付：影像、分割与演示成果

本文保留 2026-10-29 的七类目标实验数据。2026-11-02 的 58 标签注册、种子辅助管状路径、多边形编辑、预校验和服务器数据约定，见 [成员一续交付](member1-next-delivery.md)。历史数值不改写成新一轮精度。

本轮先完成本地成果演示，不部署。已提供注册式多目标 AI、两例左右肾验证、扫描范围内的骨结构示例、原骨阈值失败的精确复现，以及三例真实公开 CT 的本地演示包。2026-10-29 已把多目标选择、手动编辑、版本恢复与按标签重建接入统一网页，见 [整合演示指南](integrated-demo.md)。本次页面验收导入此前真实七标签 AI 结果并登记原推理时间，没有重复推理；以下数值保留原算法阶段验证记录。

## 四项工作的交付

1. **部位扩展：**`organs-ai` 使用真实 TotalSegmentator 2.18.0 `total` 模型，支持肝脏、左右肾、左右髋骨及左右股骨。第一例七个标签均成功重建；第二例肝脏及左右肾也成功重建。骨能力只限指定目标与扫描范围，不代表全身骨、软骨等全部学科已完成。
2. **手动修正：**已提供物理画笔、擦除、区域填充、标签保护、空间校验、子版本保存和恢复；验证擦除左肾不会改变右肾。Python/CLI 接口见 [掩膜编辑说明](mask-editing.md)，网页已接入上述功能、当前版本切换、同病例任务互斥和源版本校验。
3. **骨失败分析：**300..3000 HU 的掩膜 SHA256 与页面失败任务完全相同，保留全部连通域；原掩膜、参数、空间信息、连通域体积、前景种子及可疑接触位置已交给成员二复查。没有把删除其他骨结构当作修复；原阈值重建仍受质量拦截，同时提供可重建的骨 AI 示例供演示。
4. **演示与精度：**本地包包含三例 CT、模型、标签、参数、来源及哈希、已有人工参考和实验记录。肝脏原十例平均 Dice 0.945318，未达到 0.95；肾脏和骨组织没有独立人工真值，只验证功能，不填写精度分数。

## 输入、标签与输出约定

模型只接受 CT/HU，沿用上游训练预处理。MR、归一化强度、未知或重复目标、缺少模型、全部空结果均明确报错，不以阈值替代 AI。

固定 AI 语义为 1 肝脏、2 左肾、3 右肾、4 左髋骨、5 右髋骨、6 左股骨、7 右股骨。每次运行均输出 `label.json` 的名称和 RGBA。通用阈值的编号由调用者指定；失败骨案例为复现原结果仍用 1 表示 `bone_candidate`。**不同任务不能只按数字合并，必须先按各自 label.json 映射语义。**

输出为原图网格、xyz 数组、RAS/mm 完整 affine。`run.json.target` 兼容主标签，`targets` 提供全部目标的独立体素数和体积；缺失目标保留零值，并在 `missing_targets` 和诊断中提示。多目标 AI 不允许隐式保留最大域或统一填洞，后处理须按组织复核并另存。

## 真实结果与边界

公开回归 CT 为 122×101×112、3 mm 网格。联合推理体积：肝脏 1127.790 mL；左/右肾 137.646/189.945 mL；左/右髋骨 355.752/358.803 mL；左/右股骨 127.170/118.962 mL。七个目标均经现有重建、STL 读回和基础质检。肝脏接触 `z_max`，髋骨和股骨接触 `z_min`，存在扫描截断；所有体积均为扫描内标签体积，padding 封口不等于补全解剖。

原 `liver-ai` 单器官入口另行复跑，体积 1124.820 mL，掩膜内容哈希与旧结果完全一致。联合多目标的上游 ROI 裁剪不同，肝脏边界有少量变化。两份预测相似度不是医学精度；旧 AI、人工结果和本轮结果分别保留。

第二例 MSD `liver_0` 为 512×512×75，间距 0.703125×0.703125×5 mm。联合推理肝脏 1314.023 mL，左/右肾 153.736/156.418 mL，三个目标均成功重建。本例全肝对人工标签 `{1,2}` 并集的 Dice 0.946787、ASSD 1.134272 mm、HD95 5 mm；不替代十例基线，不作为肾脏或肿瘤精度。

第三例 MSD `liver_45` 保留已有肝脏预测、人工标签和低分分析，Dice 0.905526。没有因为低分而删除它，也没有补造此例肾脏验证。三例 CT 不能将同一例的多个器官重复计为多个患者或最终全学科验收。

## 原骨阈值案例：成员二交接

- 源为页面病例 `3e06c264-c72d-4fba-8b76-760336adda22` 使用的公开 CT。300..3000 HU，14238 体素，384.426 mL；掩膜 SHA256 为 `6f6ca2fd07a8436a755c705cbdc4245644a3717907657d913dbf08f09d6fbb38`。
- 六邻域 1227 个连通域，二十六邻域 238 个，提示大量斜向接触。最大六邻域区域仅占约 25.96%；只保留最大域会删除 284.634 mL，不能作为默认修复。
- 检出 4985 个交替分布的 2×2 体素面，提供索引及 RAS/mm 位置。这是可疑对角接触，不等同于非流形网格边数量，也不直接证明医学分割错误。
- 平滑 0 次和 10 次分别调用现有重建，均因非水密及边面数异常失败，没有发布成功 STL，增加平滑未解决此例。
- `bone-review.json` 提供前 50 个区域的体积、边界框、内部前景种子及未列出的数量。种子没有自动解剖命名，不能将某个大区域直接称为完整骨。

成员二应从原掩膜复查接触位置，修复/重网格化后记录几何改动和误差并复检。若通过 ROI/种子选择局部骨，应另存并说明目标范围。完整原始候选持续保留。

## 复现

所有输出须为新目录。默认 `organs-ai` 为左右肾，显式 `--ai-targets` 可组合本轮注册的目标。

新环境先安装 `python -m pip install -e ".[dev,ai,reconstruction,analysis]"` 并按影像指南准备 CPU/CUDA PyTorch 与模型缓存；`analysis` 包含切片预览所用 Pillow。已有环境无需重新安装模型或重下权重。

```powershell
.venv/Scripts/python.exe -m backend segment data/public_example/example_ct.nii.gz --modality CT --method organs-ai --ai-targets liver kidney_left kidney_right hip_left hip_right femur_left femur_right --device cpu --output outputs/registered_demo_new
.venv/Scripts/python.exe -m scripts.verify_registered_ai data/public_example/example_ct.nii.gz outputs/registered_demo_new --baseline-liver outputs/liver_ai_verified/mask.nii.gz --output outputs/registered_verify_new
.venv/Scripts/python.exe -m scripts.analyze_bone_case data/public_example/example_ct.nii.gz --lower 300 --upper 3000 --output outputs/bone_review_new
.venv/Scripts/python.exe -m backend segment data/public_example/example_ct.nii.gz --modality CT --method liver-ai --device cpu --output outputs/liver_compat_new
```

第二例换为 `data/msd_liver/Task03_Liver/imagesTr/liver_0.nii.gz`，选择 `liver kidney_left kidney_right`。验证脚本使用 `--truth-liver data/msd_liver/Task03_Liver/labelsTr/liver_0.nii.gz` 仅评测肝脏；不能将肝脏标注当肾脏真值。公开数据可用已有固定下载清单获取并逐文件验哈希。

## 本地交付包

结果在 `outputs/member1_showcase_20261029/`，整理后的包在其 `delivery/` 中。包内 `README.md` 提供观看顺序，`delivery-manifest.json` 记录逐文件相对路径、字节数及 SHA256。构建命令：

```powershell
.venv/Scripts/python.exe -m scripts.build_member1_delivery outputs/member1_showcase_20261029 --output outputs/member1_showcase_20261029/delivery
```

可共享统计见 [本轮摘要](experiments/member1-showcase-20261029.json)，旧十例结果见 [肝脏验证](liver-validation-10.md)。原始影像、掩膜、STL 只在本地忽略目录。代码提交前执行的推理如实记录 `48d4d25`、`dirty=true`，不冒充干净提交运行。

本轮全量回归 **167 项通过**，保留 62 条上游弃用提示；相对上一轮新增 22 项，覆盖语义标签映射、缺失目标、不支持输入/参数、原图网格、多标签统计与编辑保护、骨对角接触及内部种子。两例新增模型实际推理、十个目标的重建和读回另有真实文件证据；三例本地包共 126 个文件，已逐一核对大小及 SHA256。测试通过不替代医学精度验收。

后续仍需肾脏/骨人工真值精度验证、正式留出集、更多学科与中心线、DICOM 原文件脱敏和成员三网页接入。原阈值网格的修复属于成员二后续工作；基础质检尚未覆盖自相交和顶点流形，不能声称完整打印质量。这些不应被本轮演示成功替代。
