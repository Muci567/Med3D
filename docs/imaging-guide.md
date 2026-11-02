# 影像与算法开发指南

你负责把原始 CT/MR 转成带空间信息的分割掩膜，供另外两位同学进行三维重建和交互展示。第一版提供独立的 Python 包和命令行，后续可直接接入 FastAPI Worker。

## 当前能力与后续工作

当前提供：NIfTI、NRRD、MetaImage 和常规单帧 CT/MR DICOM 序列读取；RAS 方向重排、重采样、高斯/中值降噪、窗归一化/Z-score；阈值、物理种子区域增长、按标签连通域筛选与孔洞填充；TotalSegmentator 肝脏预训练模型适配；Dice、IoU、ASSD、HD95 评测。

注册式 `organs-ai` 已从原七类扩展到 58 个固定标签，包含肺叶、部分血管、肌群和肋骨；旧编号保持不变，`python -m backend targets` 列出完整语义与未支持项。原两例肾脏、骨阈值分析和三例演示包见 [历史阶段成果](member1-showcase.md)，最新路径/编辑交付及数据上服务器的约定见 [成员一续交付](member1-next-delivery.md)。新组织精度仍需独立人工标注。

现已提供 RAS/mm 画笔、擦除、区域填充、其他标签保护、子版本另存与恢复，并已接入网页基础编辑。续交付新增多边形蒙版和无写入预校验；这两项的页面/API 接入仍交成员三。Python/CLI 接口见 [掩膜编辑交接说明](mask-editing.md)。

已补充带人工标注的 MSD 肝脏 CT 下载、显式标签并集映射、逐病例批量推理/评测与 JSON/CSV 汇总，使用方法见 [批量评测指南](batch-evaluation.md)。公开样例验证与独立留出集验证需要区分，后者仍待完成。

下载支持默认两例及扩展十例；新增误差分析包括漏分/误分、碎片、边界接触和后处理效果对比，见 [10 例验证说明](liver-validation-10.md)。

已补充种子辅助的管状掩膜路径与分支图，不等于自动全解剖树或临床精确中轴。视神经、喉软骨、肝肿瘤专项适配和逐组织人工标注评测工具见 [专项交付说明](member1-specialty.md)，真实专项验证尚未完成。后续仍需独立精度验证、模型训练和患者数据划分、更广的专项模型、肝八段、N4 校正、非局部均值去噪。多帧 DICOM、剪切网格、DICOM SEG/RTSTRUCT 会明确拒绝导入；常规斜向正交网格通过完整 affine 保留物理位置。Web 范围见 [平台联调说明](platform-integration.md)。

## 安装环境

在 `Med3D` 目录使用 PowerShell。建议新建 Python 3.11 或 3.12 环境，基础模块支持 Python 3.11 及以上。

```powershell
python -m venv .venv
./.venv/Scripts/python.exe -m pip install -e ".[dev]"
./.venv/Scripts/python.exe -m pytest -q
```

本次工作区已创建 `.venv` 并装好基础包和 AI 包，使用了 `--system-site-packages` 复用电脑已有的 CPU PyTorch；没有修改全局环境。上面的命令用于在新电脑创建隔离环境，已有环境不必重复创建。

AI 是可选依赖。新 CPU 环境可先安装 CPU PyTorch，再安装适配包：

```powershell
./.venv/Scripts/python.exe -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
./.venv/Scripts/python.exe -m pip install -e ".[ai]"
```

GPU 环境按 PyTorch 官方说明选择对应 CUDA 版本，然后使用 `--device gpu`。AI 首次运行会联网下载官方权重，后续复用 `models/totalsegmentator/` 中的缓存。当前默认 CPU 和 3 mm 快速模型；完整分辨率使用 `--full-resolution`，显著增加资源消耗。

如果官方自动下载过慢，可以先执行以下分块预取。它只下载本适配器默认快速模式需要的两个官方模型，合计约 270 MB；支持重复执行续传，并检查分块范围、文件长度和 ZIP CRC。

```powershell
./.venv/Scripts/python.exe scripts/prefetch_liver_weights.py
```

## 下载公开样例

```powershell
./.venv/Scripts/python.exe scripts/fetch_sample.py
./.venv/Scripts/python.exe -m backend inspect data/public_example/example_ct.nii.gz --modality CT
```

样例为上游的真实 CT 回归影像，约 2.2 MB。它没有独立人工真值，仅能证明导入、推理和保存过程能运行。下载脚本验证固定哈希，详细来源见 `THIRD_PARTY_NOTICES.md`。

## 先跑通半自动流程

骨组织阈值适合用来检查输入、HU 和输出链路；阈值不能直接当作肝脏 AI 分割。

```powershell
./.venv/Scripts/python.exe -m backend segment data/public_example/example_ct.nii.gz --modality CT --method threshold --lower 300 --upper 2000 --label-id 2 --label-name bone --output outputs/bone_demo_01
```

默认保留所有连通域，避免把多骨或左右器官删掉。需要单器官筛选时显式使用 `--keep-components 1`。输出目录必须是新目录，保护已有人工或算法结果。

区域增长需要自己在查看器中选取目标内的种子。`--seed-ras R A S` 为物理毫米坐标，可重复传入多个种子；不是数组下标，也不是查看器显示的 LPS 坐标。可使用 `--roi roi.nii.gz` 限制范围，并通过 `--max-volume-mm3` 控制泄漏。ROI 必须是源影像同网格的非空标签图。

```powershell
# 先将 R A S 替换成查看器选出的数值
./.venv/Scripts/python.exe -m backend segment my_ct.nii.gz --modality CT --method region-grow --lower 300 --upper 2000 --seed-ras R A S --output outputs/region_01
```

## 接入肝脏自动分割

```powershell
./.venv/Scripts/python.exe -m backend segment data/public_example/example_ct.nii.gz --modality CT --method liver-ai --device cpu --output outputs/liver_demo_01
```

只支持 CT 且输入强度应已是 HU。NIfTI 不包含可靠模态识别信息，`--modality CT` 是调用者对输入的声明；它不会把 MR 变成 CT，也不会替任意 NIfTI 补做 HU 校准。DICOM CT 的 slope/intercept 由 GDCM 读取时应用，代码不会重复应用。

AI 使用上游训练预处理，因此禁止与自定义重采样、重定向和降噪参数混用。上游 liver 标签通过名称解析，输出统一映射为项目标签 1；没有模型或输出为空时明确报错。当前适配器没有置信度图，不把阈值结果伪装成 AI 输出。

## 独立预处理与评测

```powershell
./.venv/Scripts/python.exe -m backend preprocess data/public_example/example_ct.nii.gz --modality CT --orient-ras --spacing 1 1 1 --denoise gaussian --output outputs/preprocess_01
./.venv/Scripts/python.exe -m backend evaluate outputs/liver_demo_01/mask.nii.gz my_liver_ground_truth.nii.gz --label-id 1
```

`preprocess` 还支持 `--normalize window --window -160 240` 或 `--normalize zscore`。归一化结果供匹配的下游算法使用，不能直接交给要求 HU 输入的模型。`metadata.json` 记录单位与处理历史。

评测只接受已对齐的标签图，不会自动配准掩盖坐标错误。ASSD/HD95 使用 6 邻域边界体素中心及毫米距离，汇总双向距离；与其他评测库比较时须统一表面定义。两者都无目标时 Dice/IoU 为 `null`，不计为完美分割；缺一侧目标时表面距离为 `null`。

## DICOM 序列选择

```powershell
./.venv/Scripts/python.exe -m backend series data/my_dicom
./.venv/Scripts/python.exe -m backend inspect data/my_dicom --series-uid YOUR_SERIES_UID
```

目录有多个序列时必须用 `--series-uid` 选择，不能静默混合或自动取第一组。读取按物理位置排序，不依赖文件名和 InstanceNumber。元数据只导出空间和处理信息，不导出 PatientName/PatientID；原始 DICOM 文件保持不变。

## 与另两位同学的交接

一次成功的 `segment` 运行提供五个文件：

- `mask.nii.gz`：标签掩膜，还原至原始影像参考网格，0 为背景；交给重建同学。
- `preprocessed.nii.gz`：本次分割使用的影像网格，可能与原始网格不同；原图与结果叠加时应使用原图配 `mask.nii.gz`。
- `label.json`：标签含义和 RGBA 颜色；交给重建及前端同学。
- `quality.json`：按标签编号记录连通域、体积和边界接触提示；不等同于网格质量或精度认证。
- `run.json`：源/结果 shape、完整 affine、坐标系、毫米单位、处理参数、体积、代码版本与权重哈希。

内部 `ImageVolume.data` 数组顺序固定为 `(x,y,z)`，affine 映射到 RAS 毫米坐标。SimpleITK 的 `(z,y,x)` / LPS 转换已集中在 `volume.py`。以 nibabel 读取 NIfTI 时用文件内 affine；不要额外再翻一次左右轴。标签重采样只使用最近邻；标签消失会产生警告和历史记录。

`preprocess.orient_ras()` 重排数组轴但保留物理位置；斜采集的方向仍可能是斜的，不等于做了图像配准。剪切 affine 在导入时拒绝，避免 SimpleITK 静默纠正造成坐标偏移。

## 代码导航

- `backend/algorithms/volume.py`：空间对象、坐标转换、网格一致性。
- `backend/io_formats/`：文件读取与写出、DICOM 校验。
- `backend/algorithms/preprocess.py`：方向、重采样、去噪、归一化。
- `backend/algorithms/segmentation.py`：阈值、区域增长、后处理。
- `backend/algorithms/mask_edit.py`：物理画笔、擦除和区域填充。
- `backend/mask_edit.py`：编辑、保存与恢复的版本文件交接。
- `backend/algorithms/metrics.py`：分割指标。
- `backend/model_adapters.py`：预训练模型加载及推理。
- `backend/pipeline.py`：端到端流程与输出记录。
- `backend/tests/`：空间、HU、算法和端到端回归测试。

## Git 检查点与恢复

当前开发分支为 `feat/imaging-algorithms`，原始资料检查点为 `16ef0fa`。较大改动前先检查 `git status`，把当前需要保留的文件提交；完成改动并通过测试后再提交一次。影像、权重与输出在 `.gitignore` 中，本地保留但不会被 Git 恢复。

```powershell
git status
git add backend scripts docs pyproject.toml README.md THIRD_PARTY_NOTICES.md third_party .gitignore
git commit -m "feat: describe the completed imaging change"
git log --oneline -6
```

查看旧版可新建恢复分支，不覆盖当前分支：

```powershell
git switch -c inspect-original 16ef0fa
# 查看完成后回到开发分支
git switch feat/imaging-algorithms
```

需要撤销已提交的某次改动时，在工作区干净的前提下使用 `git revert COMMIT_ID`，它会生成反向提交并保留历史。
