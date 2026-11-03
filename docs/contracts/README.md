# 三人交接约定

由三人共同维护。重建清单 V1.1 与公共调用接口见 [模型交接契约](mesh_contract.md) 和 [重建联调指南](../reconstruction-guide.md)。其他任务协议以各模块当前实现和后续共同确认的文档为准。

已有基准为 `ImageVolume` 的 xyz/RAS/mm 约定及分割结果 `mask.nii.gz`、`label.json`、`run.json`。详见 [项目分工说明](../team-architecture.md) 与 [算法指南](../imaging-guide.md)。

成员 2 开发前与成员 1、成员 3 确认模型清单和质量报告字段；成员 3 开发前与算法开发者确认任务请求/响应、文件引用、错误码与掩膜版本。确认后的契约分别补充在本目录，并写明版本、字段单位、必填项及生产/消费双方。
