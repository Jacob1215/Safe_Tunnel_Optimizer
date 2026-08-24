"""Safe_Tunnel_Optimizer FastAPI 应用入口。

启动时：
1. init_db() 建表
2. ModelRegistry.load_all() 加载 6 模型至内存常驻
3. 装载路由：pages / geo / recommend / admin + 健康检查

生产：gunicorn -k uvicorn.workers.UvicornWorker app.main:app --bind 0.0.0.0:8000
开发：uvicorn app.main:app --reload
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.core.config import PROJECT_ROOT, get_settings
from app.core.db import init_db
from app.core.inference import get_registry

logger = logging.getLogger("safe_tunnel_optimizer")
logging.basicConfig(
    level=get_settings().log_level,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期：启动加载，停止清理。"""
    logger.info("Safe_Tunnel_Optimizer %s 启动中…", __version__)
    settings = get_settings()
    init_db()
    logger.info("数据库初始化完成：%s", settings.db_url)

    # V0.0.2：上传目录（掌子面照片/地质素描图）启动时创建
    upload_dir = settings.upload_dir_abs
    logger.info("上传目录已就绪：%s", upload_dir.as_posix())

    registry = get_registry()
    h = registry.health()
    logger.info(
        "模型加载完成：%d/%d，其中桩模型 %d 个",
        h["loaded_count"], h["total"], h["stub_count"],
    )

    yield

    logger.info("Safe_Tunnel_Optimizer 停止。")


def create_app() -> FastAPI:
    """应用工厂。"""
    app = FastAPI(
        title="Safe_Tunnel_Optimizer",
        description="公路交通隧道支护智能设计系统",
        version=__version__,
        lifespan=lifespan,
    )

    settings = get_settings()

    # 静态资源：css / js
    static_dir = PROJECT_ROOT / "app" / "static"
    static_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    # V0.0.2：上传的图片（掌子面/地质素描）通过 /uploads/<filename> 提供
    upload_dir_abs = settings.upload_dir_abs
    app.mount("/uploads", StaticFiles(directory=str(upload_dir_abs)), name="uploads")

    # 路由
    from app.api import admin, geo, pages, recommend
    app.include_router(pages.router)
    app.include_router(geo.router)
    app.include_router(recommend.router)
    app.include_router(admin.router)

    @app.get("/health", tags=["health"])
    def health():
        """健康检查：返回 6 模型加载状态，供编排层探活。"""
        return {
            "status": "ok",
            "version": __version__,
            "models": get_registry().health(),
        }

    @app.get("/api/version", tags=["meta"])
    def version():
        return {"version": __version__, "system": "Safe_Tunnel_Optimizer"}

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=settings.port,
        reload=False,
        log_level=settings.log_level.lower(),
    )
