# 开源来源与修改记录

本模块以现有开源影像工具为基础，增加项目自己的空间契约、校验、处理记录与命令行流程。未从零训练或宣称原创开发底层分割网络。

## SimpleITK

- 仓库：https://github.com/SimpleITK/SimpleITK
- 阅读的固定版本：`cfecdc73a94c7499e62c9b0825c7d8e9b43084cb`
- 原始读取示例：https://github.com/SimpleITK/SimpleITK/blob/cfecdc73a94c7499e62c9b0825c7d8e9b43084cb/Examples/DicomSeriesReader/DicomSeriesReader.py
- 原始连通阈值示例：https://github.com/SimpleITK/SimpleITK/blob/cfecdc73a94c7499e62c9b0825c7d8e9b43084cb/Examples/Segmentation/ConnectedThresholdImageFilter.cxx
- 版权：Copyright NumFOCUS；许可 Apache-2.0，全文随附于 `third_party/Apache-2.0.txt`。
- `backend/io_formats/dicom.py` 改造了读取示例：增加递归分组、显式序列选择、物理位置排序、缺层/重复层/倾斜校验、HU 转换检查和不导出患者身份字段。
- 区域增长借鉴连通阈值方法，用 SciPy 连通域实现；种子统一使用 RAS 毫米坐标。

## TotalSegmentator 和 nnU-Net

- 仓库：https://github.com/wasserth/TotalSegmentator
- 适配包固定为 `TotalSegmentator==2.18.0`；API 来源：https://github.com/wasserth/TotalSegmentator/blob/v2.18.0/totalsegmentator/python_api.py
- 官方模型说明：https://github.com/wasserth/TotalSegmentator/blob/v2.18.0/README.md
- 使用官方标为 Apache-2.0 的 `total` CT 任务及其预训练权重，原有 `liver` 入口保留；注册表已扩展到 58 类（包含肺叶、部分血管、肌群和肋骨），没有调用需要额外授权的任务。完整编号和未支持项以 `backend/ai_catalog.py` 为准。
- 底层框架：https://github.com/MIC-DKFZ/nnUNet ，许可 Apache-2.0。使用上游包，不复制修改其训练器或网络源码。
- `backend/model_adapters.py` 为项目新增适配器：限制输入 CT/HU、沿用模型训练预处理、按语义名称映射独立项目标签、保留源网格、记录实际权重 SHA256、隔离本地缓存。固定标签和功能证据见 `docs/member1-showcase.md`，不将肾脏/骨功能运行算作精度验证。
- 不将上游文章精度当作本项目实测值；此适配器当前不输出置信度图。
- 专项扩展 `backend/specialty.py` 另使用该版本公开 Apache-2.0 任务 `head_glands_cavities`、`headneck_bones_vessels`、`liver_vessels`，权重 Dataset775、776、008，裁剪使用 298。独立项目标签 59..70 与原 1..58 不冲突；没有修改或复制模型网络源码，也没有绕过需要额外许可的任务。范围限定视神经、喉软骨、肝肿瘤等具体标签，不能泛化为通用神经／软骨／肿瘤模型。

## 项目新增路径与蒙版算法

- `backend/algorithms/centerline.py` 使用 SciPy 的距离变换及项目实现的中心偏好 Dijkstra 路径树；没有复制上游中心线源码，不宣称自动亚体素中轴或临床精度。
- `backend/algorithms/mask_edit.py` 新增原生切片多边形栅格化、其他标签保护与轮廓校验，沿用项目的 RAS/mm 空间约定。
- 原始数据与模型的使用条件仍分别核验。新增数据集、权重和完整结果优先留在服务器，Git 只保存代码和不含影像的验证摘要。

## 三维重建依赖

- scikit-image：https://github.com/scikit-image/scikit-image ，使用 `measure.marching_cubes` 提取标签表面，BSD-3-Clause 许可。
- Trimesh：https://github.com/mikedh/trimesh ，使用 Taubin 平滑、网格几何计算和 STL 导出/读回，MIT 许可。
- fast-simplification：https://github.com/pyvista/fast-simplification ，通过 Trimesh 接口做三角网格简化，MIT 许可。
- python-docx：https://github.com/python-openxml/python-docx ，沿用成员 2 的 Word 报告模块，MIT 许可。
- 以上通过 `reconstruction` 可选依赖安装，未复制上游算法源码；项目新增完整 affine 应用、反射与内腔绕序处理、输出清单、失败保护与回归测试。具体运行版本写入每次重建清单。

## 公开测试影像

- 来自 TotalSegmentator 仓库固定提交 `a026545ece6708b0160068fb35e960d986cdcf34` 的 `tests/reference_files/example_ct.nii.gz`。
- 可通过 `scripts/fetch_sample.py` 下载约 2.2 MB 样例，并验证固定 SHA256。文件和来源清单保留在本地 `data/public_example/`。
- 用途是功能回归和环境验证。仓库代码许可为 Apache-2.0，此处不推定影像另有明确的独立许可，不随项目重新分发样例。
- 上游 `example_seg*.nii.gz` 是回归参考预测，不能当独立人工真值计算医学分割精度。
- 后续正式实验可从官方数据集入口了解病例、标注及其使用条件：https://doi.org/10.5281/zenodo.6802613 。训练、验证、测试须按患者划分，并核对任务标签。

## Medical Segmentation Decathlon 肝脏人工标注样例

- 原项目：http://medicaldecathlon.com/ ，Task03 Liver，数据包内部 `dataset.json` 标明 CT、标签 1 liver、2 cancer，以及 CC-BY-SA 4.0。
- 引用：Simpson et al., *A large annotated medical image dataset for the development and evaluation of segmentation algorithms*, 2019，https://arxiv.org/abs/1902.09063 。
- 下载镜像：https://huggingface.co/datasets/Novel-BioMedAI/Medical_Segmentation_Decathlon ，固定提交 `f2f9890b0576b5dbae03368dff005cc6e93c9512`。
- 镜像许可文本随附于 `third_party/CC-BY-SA-4.0.txt`；许可说明：https://creativecommons.org/licenses/by-sa/4.0/ 。
- 新增 `scripts/fetch_liver_validation.py`，按 HTTP Range 读取未压缩 TAR 中的原始 NIfTI 成员，不改写或重新分发影像/人工标签。固定成员偏移、大小及 SHA256 记录于 `scripts/liver_validation_sources.json`；不把上游整包 SHA 当成本地已验证的整包哈希。
- 选择压缩 CT 文件最小的两例公开训练病例 `liver_0`、`liver_45` 进行带人工标注的功能验证，未按预测分数选样。评测全肝时合并人工标签 `{1,2}`，预测使用 `{1}`；标签合并是评测目标定义，不改变源标签。
- 本项目未用这些病例训练；预训练模型训练数据与其是否重叠仍未知，不能称为独立留出集。详见 `docs/batch-evaluation.md`。
- 后续扩展沿用同一压缩文件大小排序规则，固定选择最小 10 例；新增八例在其首次推理前确定。`--cohort validation10` 下载 10 例，默认 `smoke2` 仍保留两例，清单分别保存。病例和取样局限见 `docs/liver-validation-10.md`。
- 专项肝肿瘤评测使用预测标签 64 对照 Task03 人工标签 2，正常肝标签 1 不参与；不沿用全肝合并标签的 Dice 作为肿瘤精度。

## HaN-Seg 人工标注队列

- 官方记录：https://doi.org/10.5281/zenodo.7442914 ，v1.0，匿名头颈 CT／MR 与专家人工 CT 器官标注；引用 Podobnik et al., *The head and neck organ-at-risk CT & MR segmentation dataset*, Medical Physics, 2023，https://doi.org/10.1002/mp.16197 。
- 数据许可 CC-BY-NC-ND-4.0：https://creativecommons.org/licenses/by-nc-nd/4.0/ 。服务器保存原包内 `LICENSE.txt` 与 `README.md`；不随本仓库发布原始或转换后的数据。
- `scripts/fetch_han_validation.py` 固定患者 01、02，在模型运行前选定，只下载选定 CT、六个对应人工标签与许可。记录 ZIP CRC、逐文件大小及 SHA256；未完整下载时不宣称验证整包 MD5。
- 视神经、腮腺、颌下腺逐项与解剖相符的人工标注比较；无匹配软骨标注时不计算软骨 Dice，不把模型预测当真值。预训练患者重叠未知，结果不称独立留出精度。
