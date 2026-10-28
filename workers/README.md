# 本地计算 Worker

运行 `python -m workers.start_worker` 启动 API 和真实计算队列；默认 `127.0.0.1:8000`，可传 `--host`、`--port`。不要再启动第二份共享工作目录的服务。

实际任务在 `backend/app/tasks/manager.py`，单个后台线程串行执行分割/重建，JSON 保存任务状态；无需 Redis/Celery。旧的空转模拟 Worker 已替换。异常重启任务明确失败，用户可以创建新任务重试；当前没有取消或跨进程调度。

[完整运行说明](../docs/platform-integration.md)
