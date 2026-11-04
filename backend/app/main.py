from contextlib import asynccontextmanager

from fastapi import FastAPI

from backend.app.api.v1.endpoints import router
from backend.app.core.config import MODEL_CACHE, WORKSPACE_DIR
from backend.app.tasks.manager import TaskManager


def create_app(workspace=None, model_cache=None):
    @asynccontextmanager
    async def lifespan(app):
        app.state.tasks = TaskManager(workspace or WORKSPACE_DIR, model_cache or MODEL_CACHE)
        yield
        app.state.tasks.close()

    application = FastAPI(title="MedRecon API", version="0.2.0", lifespan=lifespan)
    application.include_router(router, prefix="/api")

    @application.get("/api/health")
    def health():
        return {"status": "ok", "execution": "single_process_local_queue"}

    @application.get("/")
    def root_health():
        return {"status": "ok", "service": "MedRecon", "api": "/docs"}

    return application


app = create_app()
