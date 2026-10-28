# Web 后端

负责人：成员 3。已实现 FastAPI 病例管理、真实算法后台任务、切片/掩膜叠加和受控文件下载。

项目根目录安装 `pip install -e ".[platform,reconstruction]"`，运行 `python -m workers.start_worker`。接口文档在 `/docs`；前端开发服务器通过同源 `/api` 代理访问后端。

- `core/`：工作目录、模型缓存配置。
- `api/v1/`：实际挂载于 `/api` 的 HTTP 路由。
- `schemas/`：Pydantic 请求校验。
- `services/`：调用成员一 `run_segmentation` 和成员二 `run_reconstruction`。
- `tasks/`：单进程本地任务队列、病例/任务 JSON 持久化和重启处理。
- `models/`：数据库预留，当前未使用数据库。

启动、文件布局和验证见 [平台联调说明](../../docs/platform-integration.md)，接口见 [HTTP 契约](../../docs/contracts/platform-api.md)。当前不支持多 ASGI worker、鉴权或任务取消。
