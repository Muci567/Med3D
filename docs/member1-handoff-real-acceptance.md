# 成员一：标准输出与真实病例验收（2026-11-03）

本次补齐两个交付缺口：研究肝肿瘤输出与标准编辑接口兼容，以及新圈选修正在真实公开病例上的全过程验收。没有新训练、调参、下载真实数据集或重新运行 AI；不改变已有精度结论。

## 一、研究输出格式统一

`scripts.predict_tuned_liver` 现在通过 `backend.research_handoff.publish_tuned_liver` 发布标准四件套：

- `mask.nii.gz`：保持原图网格，标签仅允许 0／1，预测内容不因包装而改变。
- `label.json`：背景与候选标签的名称、中文名、类别、RGBA，以及独立研究字典范围。
- `quality.json`：按标签记录体积、连通域和检查提示；空结果、identity affine 和人工复核要求保留。
- `run.json`：版本编号、时间、原图／结果几何、原图／掩膜内容哈希、各文件哈希、目标体积、模型与研究来源、代码版本。该文件最后发布，已有文件拒绝覆盖。

实验前景 **1** 表示“肝肿瘤候选（实验，需人工确认）”，字典范围为 `experimental-liver-tumour-binary-v1`。它不是全肝标签1，也没有被改成正式专项标签64。编辑、恢复、平台结果、模型清单和 Word 报告继续传递研究标记与模型来源；网页在显示此类导入结果时明确提示实验性质。空预测不能解释为没有肿瘤。

旧推理文件不能原地修改。使用当前代码及原服务器 Python，将已记录结果转换到不存在的新目录：

```sh
python -m scripts.export_tuned_liver \
  --image /server/path/to/original_ct.nii.gz \
  --run /server/path/to/recorded_prediction \
  --output /server/path/to/NEW_STANDARD_RUN
```

转换前核验原图文件 SHA256 和旧结果中三个文件的记录哈希；网格错误、标签混用或内容变动均拒绝。原始完整 `run.json` 作为转换来源保存，新记录不会把包装时间冒充原推理时间。后续用 `_load_run`、`validate_mask_edit`、`run_mask_edit` 和平台 `mask_result` 接收标准结果。

真实服务器验证使用已有患者73的冻结肿瘤结果：`teacher-server:/home/ma/med3d-member1/results/opt-liver-014-frozen-audit-v1/selected/liver_73/`。在 `/home/ma/med3d-member1/releases/20261103-handoff-v1` 运行 `scripts.verify_research_handoff`，最终产物在 `/home/ma/med3d-member1/results/handoff-20261103-v2/`。转换后掩膜内容哈希与旧预测相同；刻意擦除1个体素、另存和恢复均通过，恢复哈希与原版相同，旧文件未变。该患者原冻结精度核验仍失败，本次是文件／编辑功能验收，未宣称真实肿瘤网格或临床精度验收。

首次服务器检查发现平台结果读取会提前导入未安装的 `trimesh`，现已改为只在实际重建时导入。算法服务器可检查掩膜交接而无需安装整套前后端／重建依赖；实际重建环境仍需原有依赖。

## 二、真实公开病例网页全过程

使用本地已有的 **Medical Segmentation Decathlon Task03 Liver，liver_0**；许可 CC-BY-SA-4.0，来源与患者文件哈希已在 `scripts/liver_validation_sources.json` 固定：

`ffc5bbc51875660f7e72a8b3b5391a8b256e3b83edffc7428041a54422d3fec7`

输入为 512×512×75，约 0.703×0.703×5 mm。分割复用2026-10-29已经完成的肝脏／左右肾真实 AI 结果，原推理编号 `4a85cfff-d033-4e6a-81de-552e67a91158`。页面显示原推理时间和“本次未重新推理”，没有将导入记录当成新推理。

使用新增的 `scripts.prepare_recorded_demo` 将原图与标准结果导入**不存在的新工作目录**，源图文件哈希、原图内容身份和结果文件都要通过校验；不能对运行中的工作目录执行。真实验收使用 `outputs/member1-real-edit-20261103/workspace/`，原有病例未修改。

Chrome 浏览器实际执行：

1. 选择左肾标签2、原生Z层53，在索引 `(160,167)`～`(162,169)` 圈选擦除。坐标经完整 affine 转成 RAS/mm，检查结果为9个体素，检查时不保存版本。
2. 保存后左肾从 **62,193→62,184** 个体素，约 **153.7141 mL**。逐体素回读确认仅标签2变为背景，共9处；肝脏标签1与右肾标签3逐体素不变，原图／旧掩膜文件不变。
3. 以平滑0生成三维模型，保留原网格的形状。基础网格门槛通过，MID 为 **54,520面**；实际 STL 回读核对水密性、绕序、边界、面数、单位和源掩膜哈希。
4. 实际 WebGL 渲染后导出 STL、基础 Word 报告和包含当前三维截图的 Word 报告。截图报告含1张1110×390图像，并核对病例、源修正任务、重建任务、标签2、RAS/mm 和许可来源记录。
5. 从网页恢复原分割，生成新版本；恢复内容哈希与原预测完全一致，对应旧模型指针失效。浏览器页面脚本错误为0。

这是为检查流程而**刻意修改9个体素并恢复**，不是医生确认的临床修正，不证明精度提升。验收截图的三维阶梯来自5 mm原层厚和关闭平滑，不能通过猜间距、重采样或删结构掩盖。基础网格检查仍不包含全局自相交和顶点流形检查。

## 证据与复现

- [结构化验收记录](experiments/member1-handoff-real-20261103.json)：服务器格式核查、真实病例逐体素检查、浏览器步骤、代码与产物哈希。
- 本地截图、模型、报告及浏览器脚本：`outputs/member1-real-edit-20261103/`；服务器完整研究掩膜留服务器，本地只取回文字核查记录。
- 后端全量 **290通过、1跳过**（Linux实验驱动）；前端构建通过，仍有既有大包提示。

导入演示的通用入口：

```sh
python -m scripts.prepare_recorded_demo \
  --image EXISTING_CT.nii.gz --run EXISTING_STANDARD_RUN \
  --workspace NEW_ISOLATED_WORKSPACE --source-json PINNED_SOURCE.json
```

`PINNED_SOURCE.json` 至少提供 `input_file_sha256`，建议同时提供 `kind/name/url/license/citation`。CLI只准备隔离演示，未新增在线任意路径导入接口、正式肿瘤推理按钮或部署服务。新推理标准格式已实现；本轮未再次启动完整 GPU 推理，实测证据是旧真实预测的无损转换和下游验证。
