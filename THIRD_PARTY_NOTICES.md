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
- 使用官方标为 Apache-2.0 的 `total` CT 任务及其预训练权重，选择 `liver`；没有调用需要额外授权的任务。
- 底层框架：https://github.com/MIC-DKFZ/nnUNet ，许可 Apache-2.0。使用上游包，不复制修改其训练器或网络源码。
- `backend/model_adapters.py` 为项目新增适配器：限制输入 CT/HU、沿用模型训练预处理、将上游 liver 类映射到项目标签 1、保留源网格、记录实际权重 SHA256、隔离本地缓存。
- 不将上游文章精度当作本项目实测值；此适配器当前不输出置信度图。

## 公开测试影像

- 来自 TotalSegmentator 仓库固定提交 `a026545ece6708b0160068fb35e960d986cdcf34` 的 `tests/reference_files/example_ct.nii.gz`。
- 可通过 `scripts/fetch_sample.py` 下载约 2.2 MB 样例，并验证固定 SHA256。文件和来源清单保留在本地 `data/public_example/`。
- 用途是功能回归和环境验证。仓库代码许可为 Apache-2.0，此处不推定影像另有明确的独立许可，不随项目重新分发样例。
- 上游 `example_seg*.nii.gz` 是回归参考预测，不能当独立人工真值计算医学分割精度。
- 后续正式实验可从官方数据集入口了解病例、标注及其使用条件：https://doi.org/10.5281/zenodo.6802613 。训练、验证、测试须按患者划分，并核对任务标签。
