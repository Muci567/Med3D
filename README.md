# Med3D · 医学影像分割与三维重建

Med3D 是三人合作开发的医学图像处理课程项目。用户可以导入 CT，在原始切片上检查和修正器官轮廓，再旋转查看对应的三维模型，导出 STL 和测量报告。每次修正都保存为新版本，便于回看某个模型来自哪一次分割。

![Med3D 工作台，三个方向的切片叠加分割轮廓，右下方显示对应的三维模型](docs/images/workbench.png)

图中使用仓库自带脚本生成的合成球体。粉色区域是阈值分割结果，右下方是由同一掩膜重建的表面模型。下方「本地体验」可复现这一视图。

## 三个模块如何协作

- **影像与算法（成员一）** 负责 NIfTI / DICOM 读取、分割和评测。阈值和种子区域增长可直接在 CPU 上运行，多器官 AI 通过 TotalSegmentator 预训练模型生成标签。分割结果保留原图的方向与体素间距，使轮廓能准确叠回切片。[算法实现](backend/pipeline.py) · [评测指南](docs/batch-evaluation.md)
- **三维重建（成员二）** 将选定器官的掩膜转换为毫米坐标下的表面网格，生成三档细节的 STL，并记录网格质检结果、体积和测量报告。[重建实现](backend/algorithms/reconstruction) · [模型输出格式](docs/contracts/mesh_contract.md)
- **交互平台（成员三）** 用 FastAPI 管理病例和计算任务，用 Vue 3 和 Three.js 展示切片与三维模型。用户可以逐层修正轮廓、恢复历史版本，再对选定版本重新建模。[前端实现](frontend/src) · [平台接口](docs/contracts/platform-api.md)

## 一次实际评测

在 Medical Segmentation Decathlon 的 Task03 Liver 训练部分，项目按压缩文件大小选取最小的 10 例 CT，使用 TotalSegmentator 2.18.0 的 CPU 快速模式分割全肝。与人工标注相比，逐例 Dice 重叠系数平均为 **0.9453**（1 表示完全重合）。最低分病例以漏分为主，约 170 mL 人工标注的肝脏区域落在预测轮廓之外。这组结果仅描述该子集，预训练数据与这批病例的重叠情况未知。[逐例结果与误差分析](docs/liver-validation-10.md)

## 本地体验

推荐 Python 3.11 和 Node.js 24。以下命令适用于 Windows PowerShell。在仓库根目录启动后端，并生成一个可供上传的合成球体样例。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[platform,reconstruction]"
.\.venv\Scripts\python.exe scripts/make_fake_data.py
.\.venv\Scripts\python.exe -m workers.start_worker
```

在第二个终端从仓库根目录启动前端。

```powershell
cd frontend
npm ci
npm run dev
```

打开[本地工作台](http://127.0.0.1:5173)，上传生成的 `fake_patient.nii.gz`，选择 CT 和合成测试来源。用强度阈值 300–600 提取球体，再生成三维模型，即可体验从切片到 STL 的流程。此路径仅需 CPU。运行真实器官 AI 需另行安装依赖并准备权重。[安装与模型配置](docs/platform-integration.md)

[开发与验证文档](docs/README.md) · [原始设计资料](docs/design) · [第三方组件与许可说明](THIRD_PARTY_NOTICES.md)
