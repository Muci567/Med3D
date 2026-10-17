# 肝脏人工标注验证与批量评测

本流程由成员 1 维护。可以批量比较已有预测，也可以先调用现有肝脏 CT 模型再评测。输入、模型、病例和标签映射均写入报告，不会自动配准或把空标签当满分。

## 下载带人工标注的 CT

在项目根目录执行：

```powershell
./.venv/Scripts/python.exe scripts/fetch_liver_validation.py
```

下载的是 Medical Segmentation Decathlon 的 Task03 Liver 两例公开训练病例 `liver_0` 和 `liver_45`，包含原始 NIfTI CT 和人工分割标签。按压缩 CT 文件大小选择两个较小病例，选择发生在推理和观察分数之前。下载量约 45 MB，通过固定 Hugging Face 镜像提交和 TAR 字节范围提取，不下载整个约 29 GB 的数据包。

脚本核对 TAR 成员名称、大小、HTTP 206 范围、长度以及每个完整文件的固定 SHA256。中断后重新执行可继续 `.part` 文件；若最终校验失败，按错误提示删除对应 `.part` 后重试。已有正确文件直接复用，已有哈希不符的文件拒绝覆盖。来源保存在本地 `data/msd_liver/source.json`，病例清单为 `data/msd_liver/liver-validation.json`。源文件与模型均不入 Git。

MSD 标签 1 为肝脏、2 为肿瘤。这里的目标是**包括肿瘤的整个肝脏**，因此人工标签取 `{1,2}` 的并集，模型输出取项目标签 `{1}`；不把它当肿瘤分割实验。原始人工标签不会被改写。

这两例来自公开训练部分，本项目未用它们训练，但尚未确认与预训练模型的数据重叠情况。结果只能作为带人工标注的流程验证，不能证明留出集泛化性能。正式实验须另行确认患者级训练/验证/测试划分和训练数据重叠。

## 扩展到 10 例并分析误差

保留默认两例下载和原清单。扩展验证使用独立的 10 例清单，延续按压缩训练 CT 文件大小排序的规则，名单为 `0,45,54,77,53,72,31,75,63,66`。前两例已在首轮测量，新增八例在推理前固定，未按分数替换病例。总下载约 284 MB，已存在的正确文件会复用。

```powershell
./.venv/Scripts/python.exe scripts/fetch_liver_validation.py --cohort validation10
./.venv/Scripts/python.exe -m backend batch-evaluate data/msd_liver/liver-validation-10.json --infer-liver --device cpu --output outputs/liver_validation_10_01
./.venv/Scripts/python.exe scripts/analyze_liver_validation.py outputs/liver_validation_10_01/report.json --output outputs/liver_analysis_10_01
```

分析会再次校验预测/人工标签哈希和网格，拒绝把后来修改过的掩膜当成原测量输入。输出 `analysis.json` 和 `diagnostics.csv`，保留失败病例；分析不会修改掩膜或切换模型。分析指标包括：

- 漏分、误分体积，precision、recall 与相对体积误差。
- 6 邻域连通域数、最大连通域占比、接触图像边界的面；这些是复核提示，不是临床异常判定。
- 各人工标签被器官预测覆盖的比例。人工标签 2 的覆盖率用于检查病灶所在区域是否被全肝预测包含，不能称为肿瘤分割精度。
- 原始 xyz 轴逐切面误差和漏分最多的切面位置，使用源 affine 解释坐标。
- 保留最大连通域、填洞两项既有后处理的反事实 Dice，以及移除真阳性、恢复漏分、增加误分的体积。这只是该验证子集上的描述性对比，不据此自动设置默认后处理。

需要 CT 叠加预览时安装可选绘图库，再显式选择最差病例数；也可追加指定病例。不会对 CT 或标签插值，显示使用 RAS 方向重排、源间距和 CT 窗口 `[-160,240]` HU。

```powershell
./.venv/Scripts/python.exe -m pip install -e ".[analysis]"
./.venv/Scripts/python.exe scripts/analyze_liver_validation.py outputs/liver_validation_10_01/report.json --output outputs/liver_analysis_10_previews --previews 3 --preview-case msd_liver_45
```

每份预览包含目标中心、漏分最多与误分最多切面的轴向、冠状、矢状视图，共九个面板。红色是人工全肝轮廓，绿色是模型预测；抽样切面用于定位误差，不能代替逐层人工审阅。正式的 10 例运行和分析记录见 [10 例验证说明](liver-validation-10.md)。

按小文件挑选会偏向较短的扫描或较低压缩体积，因此这 10 例仍是便利取样的流程验证子集；增加例数并未消除取样偏差或预训练数据重叠的不确定性。误差分析只能区分可观察的几何和标注差异，不能单靠 Dice 证明临床或模型训练层面的根因。

## 推理并批量评测

安装 AI 依赖、准备权重的方法见 [影像与算法指南](imaging-guide.md)。执行：

```powershell
./.venv/Scripts/python.exe -m backend batch-evaluate data/msd_liver/liver-validation.json --infer-liver --device cpu --output outputs/liver_validation_01
```

默认使用 3 mm 快速模型，预测仍返回原始 CT 网格。`--full-resolution` 使用完整分辨率模型，需额外下载对应权重；本次验证以快速模式为准。输出目录必须不存在，每次实验使用新目录。CPU 耗时受病例大小、硬件和模型加载影响。

输出内容：

- `report.json`：病例输入路径与 SHA256、标签映射、各病例指标、错误、耗时、汇总、代码和依赖版本。
- `cases.csv`：逐病例指标、目标体积、错误及耗时，可在 Excel 中打开。
- `manifest.json`：此次输入清单快照；相对路径仍以原清单所在目录解释，解析后的绝对路径见报告。
- `predictions/<case_id>/`：每个成功推理病例的原始网格掩膜、标签字典、影像和 `run.json`，保留实际权重来源。

逐例写入报告。个别文件缺失、模型失败或网格不一致时记录错误并继续其他病例；有错误时命令退出码为 2，全部完成时为 0。Ctrl+C 后已完成病例仍保留，报告状态为 `running`，不可解释为完整实验；另建输出目录重跑。代码不会自动恢复推理任务。

## 评测已有预测

新建 JSON 清单，文件路径相对清单所在目录解析。例如在 `data/` 中保存：

```json
{
  "schema_version": "1.0",
  "prediction_labels": [1],
  "truth_labels": [1, 2],
  "dataset": {"name": "填写数据来源", "split": "填写实际划分"},
  "cases": [
    {
      "case_id": "case_001",
      "prediction": "predictions/case_001.nii.gz",
      "truth": "annotations/case_001.nii.gz"
    }
  ]
}
```

```powershell
./.venv/Scripts/python.exe -m backend batch-evaluate data/my-cases.json --output outputs/evaluation_01
```

病例 ID 使用匿名编号，只允许英文字母、数字、下划线、连字符，长度不超过 80，且不区分大小写地唯一。普通评测清单必须有 `prediction` 和 `truth`；`--infer-liver` 清单必须有 `image` 和 `truth`，并省略 `prediction`。路径指向独立的 3D 标签文件；批量流程不接受 DICOM 目录或自动挑选序列。

单例评测同样支持明确标签映射：

```powershell
./.venv/Scripts/python.exe -m backend evaluate prediction.nii.gz truth.nii.gz --prediction-labels 1 --truth-labels 1 2
```

## 汇总解释

Dice/IoU 按病例宏平均；`std` 为总体标准差，单病例标准差为 0。报告提供每项实际纳入数、均值、标准差、最小/最大值、最差病例 ID。Dice/IoU 越低越差，ASSD/HD95 越高越差。并列时取清单中最先出现的病例。

- 两侧目标均为空：`both_empty`，所有指标为 `null`，不计满分。
- 只有一侧为空：`one_empty`，Dice/IoU 为 0，表面距离为 `null`。
- 读取、推理或网格校验失败：`error`，指标为 `null`，错误病例保留在分母统计中。

各指标仅在其非空结果上计算平均，必须连同 `total`、`evaluated`、状态计数和每项 `count` 一起解读，不能只展示成功病例均值。推理耗时包括模型加载、预测及文件导出；评测耗时包括读取标签和计算指标；总耗时另包含输入文件哈希。均不是纯网络前向耗时。

表面定义沿用 6 邻域边界体素中心，汇总双向毫米距离；距离变换在目标并集包围盒内计算，以降低原始 CT 网格的内存消耗。比较其他库时需统一表面定义。
