# 多组织、中心线与多边形编辑

这三项功能处理已有标签掩膜，不会自动识别器官；坐标遵循 xyz 数组和 RAS 毫米约定。

## 多组织分离

`POST /api/multi-organ` 接受 `mask_version` 和可选 `label_ids`。省略标签时分离所有非零标签。每个组织提供保留原标签值和空间的独立 NIfTI、三档 STL、重建清单及体素/体积统计。批处理中任一标签失败则不发布整批成果，不修改当前掩膜或单模型引用。界面提供各标签 STL、掩膜和质检清单下载。

## 中心线提取

`POST /api/centerline` 接受 `mask_version`、`label_id` 和可选正整数 `keep_components`（按原掩膜连通分量大小保留）。使用 Lee 三维骨架，输出物理点、26 邻域边、边长、端点、分叉点、节点度数、有序分支和孤立节点。闭环分支包含重复起点；各分支边长之和等于图总长。`radii_mm` 是使用体素间距计算的到背景体素中心的距离估计，不是临床管腔半径。各向异性仍影响骨架形状，分叉节点可能成簇，图总长不应解释为单根血管长度。

## 路径重建

`POST /api/centerline/path` 接受 `mask_version`、`label_id`、`structure_type`（`airway`、`vessels`、`bile_duct`、`ureter`）和可选的 `seed_point_ras_mm` / `target_point_ras_mm`。算法在中心线图上将 RAS/mm 种子映射到最近节点，用 Dijkstra 求最短路径；未提供种子时选择端点之间最长的主干近似。返回 `ordered_path`、`path_edges`、`length_mm`、`radius_mm`、分支和端点，并发布 `centerline_path.json` 与 `centerline_path.csv`。路径只在当前掩膜版本下有效，版本变化返回 409。

该功能是体素骨架图路径规划，不是亚体素临床管腔中心线；半径是距离变换估计，闭环或孤立节点没有天然起终点，真实病例仍需人工确认。

## 网格检查与修复

`backend.algorithms.quality.mesh_check.check_mesh_quality` 只负责检查；`repair.repair_mesh` 是显式修复接口，记录修复前后质量报告和每个动作。可选操作包括顶点合并、退化/重复面清理、法向修复和请求式孔洞填补。不会自动删除连通组件，也不会伪造自相交修复；请求 `remove_self_intersections=True` 或 `merge_components=True` 会拒绝执行。修复后必须重新检查并由调用方决定是否发布。

## 多边形编辑

切换圈选模式后点击切片添加顶点，拖动顶点调整；可撤销末顶点或清空。提交时自动闭合。填充只写入背景，擦除只移除目标标签，不覆盖其他组织。切片或掩膜版本变化时清空顶点，掩膜变化时清空旧分析结果。

切片预览使用固定离散标签配色：背景为黑色，标签 1 为白色，其余标签按标签值分配颜色，跨切片保持一致，避免多组织标签被二值灰度裁剪成同一种颜色。

`POST /api/mask/polygon` 接受 `mask_version`、`slice_index`、`points_xy`、`action`（fill/erase）和 `label_id`。坐标为体素索引而非毫米，仅修改一个 z 切片。拒绝重复点、零面积、自交、非相邻边接触、相邻边回折重叠和越界输入。每次成功提交保存新版本，过期版本返回 409。

每次编辑在版本目录保存 `polygon_edit.json`，记录父版本、顶点、切片、目标标签、操作和实际变更体素数；当前状态也保存该操作记录，不依赖 NIfTI 保留内存操作历史。

验证命令：`python -m pytest backend/tests/test_editing_features.py -q`。前端需要 Node/npm，在前端目录执行 `npm install` 和 `npm run build`。

回归测试覆盖：多组织文件交付与失败整批回滚、物理坐标和连通分量筛选、分支/闭环每条边恰好遍历一次、孤立节点、多边形标签保护及无效几何拒绝、HTTP 下载、过期版本冲突、失败编辑不发布版本，以及多标签预览颜色和上下方向。图分支测试使用已知骨架隔离验证图追踪，Lee 骨架算法另由物理直线用例验证。这些合成数据测试不替代真实医学数据或浏览器交互验收。