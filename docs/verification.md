# 首版运行验证记录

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
