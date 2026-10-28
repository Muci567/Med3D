# 部署配置

`docker compose -f deploy/docker-compose.yml up --build` 构建后端和前端/Nginx。页面绑定本机 `127.0.0.1:8080`，后端通过内部网络访问；workspace 和 models 持久化。

默认安装 platform/reconstruction，不安装 AI 或使用 Redis。AI 构建依赖可通过 `MED3D_EXTRAS=platform,reconstruction,ai` 选择，需另行准备权重与计算资源。当前必须单个 ASGI worker。

Dockerfile、Nginx、Compose 已补齐，但本机无 Docker，因此容器构建运行未验收。[已验证的本地启动与限制](../docs/platform-integration.md)
