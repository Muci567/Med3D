Med3D AI 分割权重包
====================

包含 TotalSegmentator 项目使用的 Dataset297（3 mm）和 Dataset298（6 mm）权重及 nnU-Net 元数据。

安装：
1. 将本压缩包解压到 Med3D 项目根目录（与 backend、frontend、models 同级）。
2. 确认存在：
   models/totalsegmentator/nnunet/results/Dataset297_TotalSegmentator_total_3mm_1559subj/.../fold_0/checkpoint_final.pth
   models/totalsegmentator/nnunet/results/Dataset298_TotalSegmentator_total_6mm_1559subj/.../fold_0/checkpoint_final.pth
3. 安装项目依赖后启动后端；页面能力检查应显示 AI 分割可用。

注意：权重文件未上传 GitHub，不能把本压缩包提交到仓库。请通过安全的文件传输方式交给合作者，并保留本包的 SHA256 校验值。
