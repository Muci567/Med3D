from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from backend.app.api.v1.endpoints import router as api_router

app = FastAPI(title="MedRecon API", description="医学影像三维重建系统后端接口")

# 允许跨域请求
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], 
    allow_methods=["*"],
    allow_headers=["*"],
)

# 【核心重构】将 /api/v1/endpoints.py 里的所有接口挂载到 /api 路径下
app.include_router(api_router, prefix="/api")

# 健康检查接口，证明服务活着
@app.get("/")
def health_check():
    return {"status": "ok", "message": "MedRecon API Server is running!"}