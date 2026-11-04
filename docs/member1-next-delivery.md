# 成员一续交付：组织覆盖、种子辅助路径与蒙版编辑

成员一职责是影像与分割算法、源网格/标签契约、算法验证和交接文件。体网格、STEP/IGS、网格修复属于成员二；页面按钮、API 任务编排和草稿/并发状态属于成员三。2026-11-03 为课程演示补齐了多边形修正、保存前校验和标签中文分类的前后端衔接；中心线及专项研究推理仍是文件／CLI 入口，未全部网页化。

当前清单与实际代码的差异见 [成员一现状审计](member1-status-audit-20261104.md)。粘贴材料中“nnunet 等于 Otsu”和“只有肝脏 AI”等判断已过时；未完成项仍以审计中的 P1/P2 边界为准。

## 数据与计算位置

按用户 2026-11-02 要求，新增数据集、权重、训练/推理和完整输出优先留在服务器。每次任务前执行 `python -m scripts.probe_member1_servers` 检查 `teacher-server` 和 `teacher-server2`，选择当时可连接、显存/内存足够且负载较低的 GPU。无空闲候选时等待或稍后重查，不抢占别人的进程。脚本仅检查资源，不自动提交任务；启动前还要核验所选机器的 Python 环境、数据哈希和输出目录。

推荐目录是各服务器用户自己的 `~/med3d-member1/{data,models,results,logs,releases}`，不改共享 Python 环境。本地保留代码、来源清单、哈希、实验摘要和必要预览。既有本地影像和已发表输出不自动删除；新实验不再在本机下载大型数据集。服务器变化时按清单复制/下载同一输入并核验哈希，不能把同一患者在两台机器运行算作两个病例。

## 区域增长 HTTP 交接

平台分割请求现在完整暴露成员一的区域增长参数：`seeds_ras_mm` 为前景种子，`exclude_seeds_ras_mm` 为排除种子，`connectivity` 只能取 1/2/3（分别对应 6/18/26 邻域），`max_volume_mm3` 为有限正数体积上限。四项只对 `region-grow` 生效；阈值分割和 AI 请求传入后返回 422，避免把算法选项静默吞掉。所有坐标按病例源影像 affine 解释为 RAS/mm，不使用前端索引坐标。

请求参数会同时保存在任务 `parameters` 和结果 `run.json.segmentation_parameters`，包括阈值、种子、连通性、体积上限、标签及后处理设置。这样成员三可以直接展示本次运行的可复现参数，成员二也能据此复现同一掩膜；空结果、种子落在范围外、排除种子与前景属于同一连通域等情况仍明确失败，不发布部分掩膜。

## MPR/MIP 算法交接

`backend.algorithms.reformat` 提供 `reslice_plane` 和 `maximum_intensity_projection`。平面输入使用原点、行/列单位方向、输出尺寸和毫米间距；采样坐标通过源影像完整 affine 转为体素索引，图像默认线性插值，标签默认最近邻。结果 `PlaneImage.metadata()` 返回 RAS/mm 原点、方向、间距、二维嵌入 affine 和源 affine。该模块已做算法级测试，但尚未接入病例 HTTP 路由或网页，因此当前页面仍不能宣称已完成标准 MPR/MIP。

`backend.algorithms.registration.register_rigid` 提供 CT/MR 影像的三维刚体配准算法层。SimpleITK 内部使用 LPS 优化，输出转换为项目 RAS/mm 变换矩阵；结果同时返回参考网格上的重采样影像、配准前后归一化误差、采样比例、迭代次数和停止原因。候选结果使确定性误差变差时回退初始变换并记录 `fallback_to_initial`。当前未接 HTTP/网页，不支持仿射、非刚性或临床配准结论。

服务器或本地文件验收可使用：

```sh
python -m backend register-rigid reference.nii.gz moving.nii.gz \
  --output results/registration-NEW --reference-modality CT --moving-modality CT
```

输出为 `moving_resampled.nii.gz` 和 `registration.json`；已有目录拒绝覆盖。

## 58 个固定 AI 标签

`python -m backend targets` 输出完整名称、中文名称、类别、编号、颜色以及不支持项。`backend/ai_catalog.py` 是注册表，原有 1..7 的含义不变，新编号从 8 起递增。`organs-ai` 沿用 TotalSegmentator 2.18.0 的 `total` CT 任务、已有 3 mm fast 权重与上游预处理。

- 原有：肝脏、左右肾、左右髋骨、左右股骨。
- 新增：五个肺叶；脾、胆囊、胃、胰腺、膀胱、前列腺；气管；主动脉、下腔静脉、门静脉及脾静脉、左右髂动脉；十个左右肌群；左右各十二根肋骨。
- 肺叶可见不代表整个肺都在扫描范围内，气管不代表完整支气管树，胆囊不代表胆管，肾/膀胱不代表输尿管，肌肉/骨不代表关节软骨。视神经、喉软骨、肝肿瘤专项入口见 [专项交付说明](member1-specialty.md)，使用独立任务／字典；已完成有限样本验证及肝肿瘤优化实验，但稳定精度未达标，见 [优化记录](member1-optimization-log.md)。外周神经、关节软骨、通用肿瘤、胆管、输尿管仍不在已完成范围内。

新运行的 `label.json` 附带 `display_name/category`，保留 `name/color` 兼容。平台 capabilities 和网页均读取共享注册表；58 个选项按器官、肺叶、气道、血管、肌肉、骨骼分类并使用中文名称，支持搜索。所有目标都受 CT/HU、原图网格、空标签和未知目标检查约束。多个组织使用同一模型产生非空标签，只能记为功能验证；独立精度需要逐组织人工真值。

服务器示例（使用自身环境和新输出目录）：

```sh
python -m backend segment ~/med3d-member1/data/public_example/example_ct.nii.gz \
  --output ~/med3d-member1/results/registered_new --modality CT --method organs-ai \
  --ai-targets liver kidney_left kidney_right lung_lower_lobe_left aorta iliopsoas_left rib_left_12 \
  --device gpu --model-cache ~/med3d-member1/models/totalsegmentator
```

## 种子辅助中心线 / 路径

Python 入口为 `backend.algorithms.centerline.extract_centerline`；文件入口为 `backend.centerline.run_centerline`。输入是带完整 affine 的标签图、标签号、一个起点和 1..32 个终点，坐标均为 RAS/mm。种子必须在目标内，不会静默吸附到别处。

```python
from backend.centerline import run_centerline
run_centerline(mask_path, new_output_dir, label_id=20,
               start_ras_mm=start_point, ends_ras_mm=[end_a, end_b])
```

算法在原网格内用物理边长和距离背景的中心偏好构造最短路径树。26 邻域斜边要求经过的体素全部为同标签前景，拒绝通过角点接触把两个管腔连起来。多终点共享主干，只计算一次图的总长度；源掩膜和其他连通域均保留。默认最多 20 万目标体素，显式上限可调到 200 万；距离场包围盒超过 3200 万体素时拒绝，要求调用者明确选 ROI，不偷偷降采样。

输出 `centerline.json`（每条路径、分支节点、边、RAS 点列、长度）、`points.csv` 和 `run.json`（源掩膜哈希、几何、参数、代码版本、质量和文件哈希）。同名目录拒绝覆盖，失败不发布成功标记。

CLI：`python -m backend centerline mask.nii.gz --output NEW_DIR --label-id 20 --start-ras R A S --end-ras R A S`，重复 `--end-ras` 可指定分支。20 只对本项目主动脉 AI 字典有效，其他任务按自己的字典指定。

这是需要用户种子的体素中心路径，尚非自动完整解剖树提取、亚体素精确中轴、狭窄分析或专科临床适配。`wall_distance_mm` 是到背景体素中心的 EDT 距离，不应直接解释为临床管径。路径算法可以接收已验证的气道/胆管/输尿管掩膜，但本轮不因此声称已经具备这些结构的自动分割。

## 多边形蒙版和保存前校验

原 `brush/erase/fill` 保留。新增 `polygon`，只在显式原生切片内栅格化闭合多边形，支持凹多边形；拒绝自相交、退化、非同平面/跨层轮廓。顶点使用 RAS/mm，边界上的体素中心包含在区域内。默认保护其他标签，`mode=erase` 只删目标，不能跨组织擦除。每操作体积上限、不可变保存和恢复校验继续适用。

```json
{"op":"polygon","mode":"add","label_id":2,"slice_axis":2,
 "vertices_ras_mm":[[0,0,10],[8,0,10],[8,8,10],[0,8,10]],
 "overwrite":false,"max_volume_mm3":1000}
```

示例数字仅说明结构，必须改成当前病例拾取坐标。文件入口仍是 `run_mask_edit` / `python -m backend edit-mask`。

新增 `validate_mask_edit(parent_run_dir, operations, label_dictionary=None)` 与 `python -m backend validate-edits PARENT --operations ops.json`，在不发布文件、不改变原输入的情况下，顺序执行整批操作，返回每笔改变体素数和最终改变体素数。失败 `ValueError.operation_index` 为从 0 开始的出错操作索引；消息按从 1 开始显示。

2026-11-03 已接入 HTTP 与网页：`POST /api/cases/{case_id}/mask-edits/validate` 接收 `source_task_id` 和 `operations`，成功返回每笔及最终改变体素数，不创建任务、不改病例、不发布文件。失败为 422，`detail.operation_index` 从 0 开始，网页显示第几笔并支持单独删除；源版本变化、跨病例或病例忙碌返回 409。校验在计算前后核对版本；仍不预占版本，实际保存另行核对 `source_task_id`。

网页提供“圈选补画／圈选擦除”：按住鼠标沿边界拖动，松开闭合，至少三个不同体素，最多 512 个顶点。画笔、擦除、填充继续保留。彩色轮廓是草稿示意，不是试算后的掩膜。点击“检查修正”可查看每笔变化；保存时自动重查整批。提交排队后保留草稿，任务成功后才清除；校验／请求／任务失败均保留当前页面的草稿，可删错笔重试。草稿仅在当前页面内存中，关闭或重载网页不保证保留。

修复了 NIfTI affine 经 float32 存储后，轮廓顶点在整数体素中心附近产生微小偏差导致边缘漏选的问题。仅对距离整数不超过 `1e-5` 个体素的顶点分量吸附，真实亚体素轮廓仍保留；没有改变原影像 affine 或重采样影像。

## 验证与精度边界

`python -m scripts.verify_member1_extension IMAGE AI_RUN --output NEW_DIR` 复核真实 AI 的源网格和哈希，输出代表性组织切片、主动脉种子路径及预览、多边形删除/恢复、错误笔划定位记录，并验证原推理文件和其他标签未被改变。此脚本复用传入的实际预测，不重复调用 AI，也不伪造人工标注。扫描内没有的目标保持空值并列出，不能把它填成成功组织。

旧十例肝脏宏平均 Dice 0.945318，低于 0.95。新组织尚缺独立人工真值；中心线使用合成直管/分叉及真实预测掩膜作功能验证，不能给出临床精度分数。神经、软骨、肿瘤等需要合适的模型、带来源和使用条件的数据、按患者划分的独立验证。应先完成这些条件，再填写达标结论。

原骨阈值失败材料继续使用 `outputs/member1_showcase_20261029/bone_review`；所有结构和可疑接触保留，由成员二处理网格修复并记录误差。新肋骨预测不替代原失败案例的解释。

本轮实测统计、服务器实际位置和复现命令已在 `docs/experiments/member1-extension-20261102.json` 中记录；不把注册数量当精度、病例数量或全学科验收结果。

2026-11-03 续交付：已补齐研究肝肿瘤标准输出／旧结果转换，以及真实MSD肝肾病例“圈选—检查—保存—重建—截图报告—恢复”的网页验收，见[标准输出与真实病例验收](member1-handoff-real-acceptance.md)。本次未新增训练或精度试验。

## 2026-11-02 实际验收

结果见 [实验摘要](experiments/member1-extension-20261102.json)。本地全量后端 **214 项通过**（73 条上游弃用提示）；第一台服务器成员一相关测试 **77 项通过**（3 条上游提示）。两处验证使用相同代码文件哈希。新增算法未引入新的必需 Python 依赖。

本轮选择 `teacher-server` 的 GPU 0（RTX 4090 D），已在项目自己的 `/home/ma/med3d-member1/.venv` 中执行真实 GPU 推理。Python 3.12、PyTorch 2.6.0+cu124、TotalSegmentator 2.18.0、nnU-Net 2.8.1；完整版本在摘要中。共享环境曾有 NumPy/SciPy 二进制兼容问题，修复安装仅发生在项目私有环境，未卸载/修改共享包。

- 数据：`/home/ma/med3d-member1/data/public_example/`；权重：`/home/ma/med3d-member1/models/totalsegmentator/`。
- 最终成果：`/home/ma/med3d-member1/results/extension-20261102-final/`；日志：`/home/ma/med3d-member1/logs/extension-20261102-final.log`。此前成功结果仍保留在 `extension-20261102`，未被覆盖。
- 58 个注册目标中 43 个产生非空预测；其余 15 个逐项记录，需结合扫描覆盖和模型漏检复核。只有一例患者，非独立精度验证。
- 主动脉种子辅助路径约 **165.061 mm**，全部路径点和连接均在所选标签内；多边形擦除左肾 1 个体素，其他标签不变，恢复后内容哈希与原版一致。
- 本机已有小样本 CPU 结果与服务器 GPU 使用相同输入和权重哈希，但有 26 类体素计数不同；运行设备、Torch 版本和数值实现不同，不能要求预测逐字节一致，也不能将一致性算成医学精度。

检查两台服务器后，用所选机器自己的 Python/目录和新输出名称执行：

```sh
/home/ma/med3d-member1/.venv/bin/python \
  /home/ma/med3d-member1/releases/20261102/scripts/run_member1_server.py \
  --workspace /home/ma/med3d-member1 \
  --output /home/ma/med3d-member1/results/NEW_RUN --gpu 0
```

脚本启动前再次检查指定 GPU 的空闲显存/利用率，使用 GPU UUID 防止多卡编号错位；核验输入和权重是否就绪，记录代码文件哈希和运行环境，拒绝覆盖已有结果。第二台本轮 SSH 曾间歇超时，未安排任务；以后资源与环境核验合格时再切过去。当前资源检查不是跨机器任务调度服务，也不会停止其他人的任务。
