# 成员一：掩膜编辑与版本文件交接

成员一已提供物理画笔、擦除、区域填充、按标签统计与诊断、另存子版本和恢复旧结果。2026-10-29 已接入统一网页：鼠标拾取经完整 affine 转为 RAS/mm，编辑与恢复通过病例任务保存新版本，并用源任务编号拒绝过期提交；修正后可自动重建。平台保护其他器官，不开放跨标签覆盖。当前是本机单用户版本检查，尚无多用户鉴权。网页用法见 [整合演示指南](integrated-demo.md)，本文继续说明底层算法及文件交接。

## 能力和约定

- 输入为 `ImageVolume(kind="label")`，数组顺序 xyz，完整 affine 映射到 RAS mm。支持已有影像模块接受的斜向、反射及各向异性网格；剪切网格仍明确拒绝。
- 点和半径使用物理毫米。`slice_axis=0/1/2` 指**原数组 x/y/z 的单个切片**，不是标准矢状/冠状/轴位 MPR；省略或设为 null 则为三维编辑。
- 连续画笔在相邻采样点之间填充管状笔划，避免鼠标采样稀疏留下空隙。单切片笔划的点必须落在同一层。
- 默认保护其他标签。画笔只写背景或同标签；擦除仅清除指定标签；覆盖其他标签须由画笔/填充显式传入 `overwrite=true`。前端应先说明覆盖含义。
- 区域填充使用二维 4 邻域或三维 6 邻域，同一源标签的连通区域整体替换。背景区域接触切片/影像边界时拒绝填充，避免一次误点击填满整个背景；应先闭合轮廓或改用画笔。
- 可选 `max_volume_mm3` 限制**每个操作**改变的体积，超过时整次调用失败。失败不修改输入对象，也不发布新的成功结果。
- 手动编辑允许保存空标签，`quality.json` 标记 `empty_target`；空标签不等于重建成功，成员三须禁用对应标签的重建，成员二的重建算法也会拒绝缺失标签。

## 纯算法接口：交给成员三

```python
from backend.algorithms.mask_edit import apply_mask_edits

# points_ras_mm 来自拾取位置经完整 affine 转换后的物理坐标。
operations = [{
    "op": "brush",                 # brush / erase / fill
    "label_id": 1,
    "points_ras_mm": [[98.0436706543, 164.3190002441, 394.3017578125]],
    "radius_mm": 1.2,
    "slice_axis": 2,
    "overwrite": False,
    "max_volume_mm3": 200,
}]
edited = apply_mask_edits(labels, operations)
```

上述坐标来自本地公开肝脏样例，仅用于解释数据格式。其他病例必须使用其自身的拾取坐标，不能复制这些数值作为通用种子。输入笔划集合必须是非空 JSON 数组；未知操作、未知参数、非法标签、非有限半径和越界坐标均明确报错。

区域填充将 `points_ras_mm/radius_mm` 换成 `seed_ras_mm: [R,A,S]`；其余参数一致。每次成功操作在返回对象的 `history` 中记录操作、参数、改变体素数及物理体积。输入数组保持不变。

## 文件接口：保存、重开、恢复

```python
from backend.mask_edit import run_mask_edit

report = run_mask_edit(
    "outputs/liver_ai_verified", "outputs/liver_edit_01", operations=operations,
)
# 恢复不是覆盖旧文件，而是在当前版本后创建一个恢复版本。
restored = run_mask_edit(
    "outputs/liver_edit_01", "outputs/liver_restore_01",
    restore_run_dir="outputs/liver_ai_verified",
)
```

父目录必须是成功的 `segment` 或 `edit-mask` 结果，包含 `mask.nii.gz`、`label.json`、`run.json`。父掩膜的内容哈希和网格须与记录一致；新版还校验掩膜、标签字典和诊断文件的文件哈希。旧版成功 AI 结果可直接作为第一版来源，无须重新推理。

每个新目录输出：

- `mask.nii.gz`：保留原始源网格的修正掩膜，可直接交给成员二。
- `label.json`：标签编号、名称和 RGBA 颜色。新增标签时，传入完整的 `label_dictionary`，不得缺少已有注册标签。
- `quality.json`：以标签编号字符串为键，记录体素数、mL 体积、6 邻域连通域数、最大域占比、边界接触与提示。
- `run.json`：源/结果几何、代码版本、操作记录、标签统计、文件哈希，以及 `root_run_id / parent_run_id / restored_from_run_id`。

`target` 兼容原主标签统计，`targets` 保存全部注册组织的统计，包括已被擦空的标签。每次保存生成新 `run_id`，从不覆盖旧目录。恢复要求源影像身份和版本根一致，不能将其他病例或无关版本的掩膜套入当前结果。

所有文件先在临时目录计算和校验，再独占创建目标目录；`run.json` 最后发布，写出异常时清理由本次调用创建的文件。当前版本指针切换、并发编辑 409、会话内撤销/重做、页面历史恢复仍由成员三实现；不能把此文件接口当成完整的多人版本服务。

新分割结果也新增 `quality.json` 和同结构的 `run.json.quality`，原有掩膜及主要返回字段保持兼容。诊断是复核提示：多骨结构有多个连通域可能完全合理，不能默认删除至最大域，也不能据此宣布网格可打印或 AI 达标。

## 命令行

将操作数组保存为 UTF-8 的 `operations.json`（允许 BOM），再执行：

```powershell
.venv/Scripts/python.exe -m backend edit-mask outputs/liver_ai_verified --operations operations.json --output outputs/liver_edit_01
.venv/Scripts/python.exe -m backend edit-mask outputs/liver_edit_01 --restore-run outputs/liver_ai_verified --output outputs/liver_restore_01
```

新增标签可传 `--label-dictionary labels.json`。`--operations` 与 `--restore-run` 二选一，恢复不能同时变更标签字典。既有输出目录会明确拒绝写入。

## 真实公开样例复现

```powershell
# 使用此前已成功的公开 CT 肝脏 AI 结果，不重新加载模型。
.venv/Scripts/python.exe -m scripts.verify_mask_edit outputs/liver_ai_verified --output outputs/member1_edit_demo_new --reconstruct
```

脚本自动选择掩膜内部一个体素，刻意擦除，再分别补画和恢复原版；检查原文件未改变、两种恢复结果的掩膜内容哈希与原版相同，并可选将修正掩膜交给已有重建流程。它验证的是编辑链路，**不是医生修正、模型精度提升或新一轮 AI 推理验证**。

本轮最终真实样例验证输出位于本地忽略目录 `outputs/member1_edit_verified_20261029_final/`，可共享统计见 [验证摘要](experiments/mask-edit-integration-20261029.json)。源掩膜为 122×101×112、3 mm 网格，原体积 1124.82 mL，刻意改变 1 个体素即 27 mm³，修正后 1124.793 mL；补画和恢复均与原版内容哈希一致，修正掩膜重建成功。基础网格检查仍未覆盖自相交和顶点流形，不宣称完整打印质量。代码运行时尚未提交，验证记录如实保留 `dirty=true`。

全量 `.venv/Scripts/python.exe -m pytest -q` 为 **145 项通过**，保留 62 条上游弃用提示。本轮新增 33 项编辑回归，覆盖斜向/反射/厚层、连续笔划、其他组织保护、二维/三维填充、越界与体积限制、另存重开、连续编辑历史、恢复、哈希及源网格不一致拒绝、写盘失败清理和 CLI；原有 112 项回归保持通过。

## 尚未完成的成员一工作

以上 145 项测试和单体素结果是编辑首轮的历史验证记录。其后已有多器官适配和网页基础编辑/恢复，2026-11-02 又补充了 58 标签注册、多边形蒙版、`validate_mask_edit` / `validate-edits` 无写入预校验和种子辅助管状路径，接口见 [成员一续交付](member1-next-delivery.md)。新增 polygon 和预校验的 HTTP/UI 接入仍属成员三。独立新组织精度、正式留出集和 DICOM 原文件脱敏尚需后续验证；不能将功能运行当作精度提升。
