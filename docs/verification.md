# 影像与算法运行验证记录

验证日期为 2026-10-16，环境为 Windows、Python 3.13.12、CPU PyTorch 2.13.0。使用工作区 `.venv`，AI 包固定为 TotalSegmentator 2.18.0，底层 nnunetv2 2.8.1。

## 公开 CT 功能验证

输入为固定上游样例 `data/public_example/example_ct.nii.gz`，SHA256 为 `dbd3ae6d614d1d7ef3a46925c30c70038ed52da6b37fdd6afdc7b9b71387e3e1`。其 shape 为 `(122,101,112)`、间距为 3 mm；文件未声明空间单位，读取时告警并显式记录按毫米解释。

骨组织阈值流程使用 300～2000 HU，输出项目标签 2，共 13,982 个体素，体积 377.514 mL。这是阈值候选结果，不作精确骨组织标注或医学精度证据。

肝脏 AI 使用 `total` 任务、3 mm 快速模型及 liver ROI，CPU 推理成功，输出项目标签 1，共 41,660 个体素，体积 1,124.82 mL。已检查输出与输入 shape/affine 一致、标签集合为 `{0,1}`、体素计数和毫米体积计算一致；轴向、冠状、矢状预览已人工查看，确认输出区域与影像叠加。

初次试跑文件位于 `outputs/liver_ai_smoke/`；代码提交后的确认运行位于 `outputs/liver_ai_verified/`：`mask.nii.gz`、`preprocessed.nii.gz`、`label.json`、`run.json`；额外验证预览为 `preview.png`。权重来源、实际检查点 SHA256 和依赖版本记在 `run.json`。下载的两个官方模型已通过 ZIP CRC，缓存位于 `models/totalsegmentator/`。

这些结果只证明功能能运行，没有独立人工真值，不报告肝脏 Dice 达标或医学准确性。上游回归预测未被当作人工真值。

## 自动回归

运行命令：

```powershell
./.venv/Scripts/python.exe -m pytest -q --cov=backend --cov-report=term-missing
```

覆盖非零 origin、非单位 direction、反射 affine、LPS/RAS、xyz/zyx、各向异性与文件往返；还覆盖 CT 单层及逐层 HU 校准、物理排序、缺层与重复层、多序列选择、标签消失告警、种子越界与冲突、ROI、最大区域体积、多个连通域、空结果、模型缺失、标签映射和不覆盖已有运行。

当前 39 项测试全部通过。覆盖率统计排除测试文件自身，业务代码行覆盖率为 85%，空间对象模块为 90%。

## 环境限制

`pip check` 检出了复用系统包时已有的两项版本冲突：moviepy 要求 Pillow <12，但电脑已有 Pillow 12.3.0；numba 要求 NumPy <2.5，但电脑已有 NumPy 2.5.1。本次基础测试和实际肝脏推理已通过，没有改动这些全局安装。换电脑或扩展到依赖 numba 的功能时，应按开发指南创建完全隔离的环境并核验依赖。

SimpleITK 导入有三个 SWIG 类型的弃用告警，未影响本次测试结果。GPU、MR AI、全分辨率模型、临床真实采集异常覆盖与推理性能目标尚未验证。

## 2026-10-17：人工标注样例与批量评测

本次先执行 `git pull --ff-only origin main`，结果为 Already up to date；远端 `main` 与 `feat/imaging-algorithms` 均在 `cc56d10`，未发现他人新增提交。后续批量流程与下载脚本提交为 `05bea64`，以下实际运行均基于该提交，批量报告和两个推理报告中的 `git.dirty` 均为 `false`。

通过固定镜像取得 MSD Task03 Liver 两例公开训练部分的 CT 和人工标签：`liver_0` 为 `(512,512,75)`、间距 `(0.703125,0.703125,5)` mm；`liver_45` 为 `(512,512,74)`、头部记录间距 `(1,1,1)` mm。原始 NIfTI 均声明毫米单位；沿用源文件空间信息，不自行推定或修正层间距。每例影像与人工标签的 shape/affine 一致，标签集合均为 `{0,1,2}`。

这两例是按压缩 CT 文件大小预先选择的最小两例，未按模型分数筛选。本项目未用它们训练，但尚未证明与预训练模型训练集无重叠，属于**带人工标注的功能验证子集**，不能视为独立留出集。

运行命令：

```powershell
./.venv/Scripts/python.exe scripts/fetch_liver_validation.py
./.venv/Scripts/python.exe -m backend batch-evaluate data/msd_liver/liver-validation.json --infer-liver --device cpu --output outputs/liver_validation_20261017
```

继续使用 TotalSegmentator 2.18.0 的 `total` 任务、3 mm 快速模式、CPU 和缓存权重。预测使用项目标签 1，人工真值取标签 `{1,2}` 的并集，目标是含肿瘤的整个肝脏。

- `msd_liver_0`：Dice **0.946543**，IoU 0.898512，ASSD 1.127622 mm，HD95 5 mm；预测体积 1309.907 mL、真值体积 1366.052 mL；推理及导出 59.681 秒，评测 1.577 秒，总计 61.287 秒。
- `msd_liver_45`：Dice **0.905526**，IoU 0.827361，ASSD 2.620406 mm，HD95 9 mm；预测体积 1099.514 mL、真值体积 1220.564 mL；推理及导出 46.279 秒，评测 2.430 秒，总计 48.736 秒。

共 2 例完成，`ok=2`、`one_empty=0`、`both_empty=0`、`error=0`。病例宏平均 Dice **0.926034**，总体标准差 0.020509；IoU 0.862937，ASSD 1.874014 mm，HD95 7 mm；各指标有效样本数均为 2，最差病例均为 `msd_liver_45`。两例总耗时 110.023 秒，包含文件哈希、模型加载和导出，不是纯模型前向耗时。

本地完整报告为 `outputs/liver_validation_20261017/report.json` 和 `cases.csv`；逐例 `run.json` 保留实际权重 SHA256。`annotation-preview.png` 提供两例轴向、冠状、矢状原图与人工/预测轮廓叠加，已查看，确认叠加坐标一致，同时可见病例 45 局部欠分割。预览使用无插值的 RAS 方向重排，未对源数据重新采样。抽样切面查看不等同于逐层人工审阅。

下载脚本从空目录实际下载了数据集元信息和两份人工标签，HTTP 范围及固定哈希均通过；完整 CT 文件同样从固定镜像范围取得并逐文件核对哈希，二次执行下载脚本复用正确缓存。来源、成员偏移、字节数及固定哈希见 `scripts/liver_validation_sources.json`，数据使用说明见 [批量评测指南](batch-evaluation.md)。

回归测试新增标签并集合并、各向异性与边界处裁剪距离等价性、跨目录清单解析、空结果分母、缺失文件、错网格、失败后继续、输出保护、中断后保留报告、HTTP 忽略 Range/范围错误/短响应、续传与哈希失败保护。当前 **63 项全部通过**，业务代码覆盖率 **87%**，批量模块为 **94%**。保留此前的 3 项 SWIG 弃用告警；未验证 GPU 和全分辨率推理。

## 2026-10-17：扩展十例与低分病例复核

已按原文件大小排序规则固定扩展到 10 例并全部完成 CPU 推理和人工标签评测。全部成功、无空目标、无失败；Dice 宏平均 **0.945318**，总体标准差 0.015416；总耗时 511.629 秒。前两例掩膜文件哈希与首轮一致。该均值变化来自样本组成，未修改模型默认设置。

最差三例为 45、31、77。已完成误差体积、逐切面、碎片、边界接触、参考子标签覆盖以及两种后处理对比。病例 45 主要漏分，31 主要误分；保留最大域和填洞的宏平均 Dice 增量均不足 0.00003，填洞还使两例略降，因此保留现有默认策略。

推理来自干净提交 `79a5bee`，最终九面板分析来自干净提交 `041aa17`；新增 `mask_quality()` 可供平台同学调用。现有 **73 项测试通过**，业务覆盖率 **88%**，新增诊断模块 **99%**。运行命令、完整数据局限、逐例分数和复核结论见 [10 例验证记录](liver-validation-10.md)，可随 Git 共享的具体数值、模型/输入/报告哈希见 [实验摘要](experiments/liver-validation-10-20261017.json)。源影像、权重和预览仍在本地忽略目录。
