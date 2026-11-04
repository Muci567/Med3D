# 几何计算

负责人：成员 2。`measure.py` 提供 RAS/mm 坐标距离、角度、折线长度以及封闭网格体积/面积计算；非法输入和未定义体积抛出 ValueError。

在此实现毫米域下的长度、面积、体积等几何计算，以及曲率、平面截面、模型比较和可序列化测量标注。模型比较明确返回有限顶点采样的近似距离，不称为严格 Hausdorff 距离；曲率和截面结果也记录计算方法及边界限制。植入物设计留到后续阶段。

新增接口：`curvature.estimate_vertex_curvature`、`section_measure.section_measure`、`model_compare.compare_meshes` / `deviation_colors`、`annotation.make_annotation` / `save_annotations`。
