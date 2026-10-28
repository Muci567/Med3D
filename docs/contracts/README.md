# 三人交接约定

由三人共同维护。已实现 [平台 HTTP 契约 v1](platform-api.md) 与 [模型输出契约 v1.1](mesh_contract.md)；请求 Schema 由 FastAPI/Pydantic 提供，独立模型 JSON Schema 尚未建立。

已有基准为 `ImageVolume` 的 xyz/RAS/mm 约定及分割结果 `mask.nii.gz`、`label.json`、`run.json`。详见 [项目分工说明](../team-architecture.md) 与 [算法指南](../imaging-guide.md)。

成员 2 开发前与成员 1、成员 3 确认模型清单和质量报告字段；成员 3 开发前与算法开发者确认任务请求/响应、文件引用、错误码与掩膜版本。确认后的契约分别补充在本目录，并写明版本、字段单位、必填项及生产/消费双方。
