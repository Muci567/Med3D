import logging

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.app.api.v1.endpoints import router as api_router

logger = logging.getLogger(__name__)

app = FastAPI(
    title="MedRecon API",
    description="MedRecon 平台：持久化版本树、语义标签或连通域分离、多边形编辑与 RAS/mm 三维骨架；连通域不代表器官识别",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(
    request: Request,
    exc: StarletteHTTPException,
):
    message = exc.detail if isinstance(exc.detail, str) else "请求失败"
    data = {} if isinstance(exc.detail, str) else {"details": exc.detail}

    return JSONResponse(
        status_code=exc.status_code,
        content=jsonable_encoder(
            {
                "code": exc.status_code,
                "message": message,
                "data": data,
            }
        ),
        headers=exc.headers,
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(
    request: Request,
    exc: RequestValidationError,
):
    errors = [
        {
            "loc": list(error["loc"]),
            "msg": error["msg"],
            "type": error["type"],
        }
        for error in exc.errors()
    ]

    return JSONResponse(
        status_code=422,
        content={
            "code": 422,
            "message": "请求参数校验失败",
            "data": {"errors": errors},
        },
    )


@app.exception_handler(ValueError)
async def value_error_handler(
    request: Request,
    exc: ValueError,
):
    return JSONResponse(
        status_code=400,
        content={
            "code": 400,
            "message": str(exc),
            "data": {},
        },
    )


@app.exception_handler(Exception)
async def unexpected_error_handler(
    request: Request,
    exc: Exception,
):
    logger.error(
        "请求失败：%s",
        request.url.path,
        exc_info=(type(exc), exc, exc.__traceback__),
    )

    return JSONResponse(
        status_code=500,
        content={
            "code": 500,
            "message": "服务处理失败，已保留上次成功成果，请查看后端日志",
            "data": {},
        },
        # 未处理异常的响应由外层错误中间件生成，需要补充跨域响应头。
        headers={"Access-Control-Allow-Origin": "*"},
    )


app.include_router(api_router, prefix="/api")


@app.get("/")
def health_check():
    return {
        "code": 0,
        "message": "ok",
        "data": {
            "status": "running",
            "service": "MedRecon",
        },
    }
