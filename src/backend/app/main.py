"""FastAPI 应用入口：启动时初始化数据目录、SQLite 建表与鉴权路由挂载。"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app import __version__
from app.api import auth as auth_api
from app.api import health as health_api
from app.api import kid_homework as kid_homework_api
from app.api import kid_voice as kid_voice_api
from app.api import media as media_api
from app.api import parent_homework as parent_homework_api
from app.auth.security import LoginRateLimiter
from app.config import Settings, get_settings
from app.db import dispose_db, ensure_data_directories, init_db


def create_app(settings: Settings | None = None) -> FastAPI:
    """应用工厂：测试可注入独立 `Settings`（临时 DATA_DIR、固定口令等）。"""
    app_settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        # 启动：建立持久化目录 + SQLite 四表与索引
        ensure_data_directories(app_settings.data_dir)
        init_db(app_settings)
        try:
            yield
        finally:
            # 关闭：释放数据库连接池
            dispose_db()

    application = FastAPI(
        title="作业小助手 API",
        version=__version__,
        lifespan=lifespan,
    )
    application.state.settings = app_settings
    application.state.login_rate_limiter = LoginRateLimiter(
        max_failures=app_settings.login_max_failures,
        window_seconds=app_settings.login_failure_window_seconds,
    )

    application.include_router(health_api.router)
    application.include_router(auth_api.router)
    application.include_router(media_api.router)
    application.include_router(parent_homework_api.router)
    application.include_router(kid_homework_api.router)
    application.include_router(kid_voice_api.router)
    return application


app = create_app()


if __name__ == "__main__":  # pragma: no cover - 本地调试入口
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=os.getenv("APP_HOST", "127.0.0.1"),
        port=int(os.getenv("APP_PORT", "8000")),
        reload=True,
    )
