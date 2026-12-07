"""FastAPI 应用入口：启动时初始化数据目录、SQLite 建表、鉴权路由与静态前端托管。"""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.api import auth as auth_api
from app.api import health as health_api
from app.api import kid_homework as kid_homework_api
from app.api import kid_voice as kid_voice_api
from app.api import media as media_api
from app.api import parent_homework as parent_homework_api
from app.auth.security import LoginRateLimiter
from app.config import DEFAULT_WEAK_SECRETS, Settings, get_settings
from app.db import dispose_db, ensure_data_directories, init_db

logger = logging.getLogger(__name__)


def _warn_weak_production_secrets(settings: Settings) -> None:
    """生产环境仍使用模板默认密钥时输出 WARNING（不阻塞启动）。"""
    if settings.app_env != "production":
        return
    weak_names = [
        env_name
        for env_name, (attribute, default_value) in DEFAULT_WEAK_SECRETS.items()
        if getattr(settings, attribute) == default_value
    ]
    if weak_names:
        logger.warning(
            "生产环境仍在使用模板默认密钥：%s。请立即在 src/.env 中替换为随机强口令"
            "（COOKIE_SECRET 建议使用 `openssl rand -hex 32` 生成），"
            "否则存在会话伪造与未授权访问风险。",
            "、".join(weak_names),
        )


def _resolve_inside_static_root(static_root: Path, full_path: str) -> Path:
    """把请求路径安全解析到静态根目录内，越界或穿越一律 404。"""
    normalized = full_path.replace("\\", "/")
    if "\x00" in normalized:
        raise HTTPException(status_code=404, detail="页面不存在")

    segments = [segment for segment in normalized.split("/") if segment]
    if any(segment in (".", "..") for segment in segments):
        raise HTTPException(status_code=404, detail="页面不存在")

    try:
        candidate = (static_root / normalized).resolve()
    except (OSError, ValueError) as exc:  # 非法路径字符等
        raise HTTPException(status_code=404, detail="页面不存在") from exc

    if candidate != static_root and not candidate.is_relative_to(static_root):
        raise HTTPException(status_code=404, detail="页面不存在")
    return candidate


def _mount_static_frontend(application: FastAPI, settings: Settings) -> None:
    """挂载打包后的前端静态资源与 SPA 历史路由回退（仅生产镜像内生效）。"""
    static_dir = settings.static_dir
    if static_dir is None:
        return
    index_file = static_dir / "index.html"
    if not index_file.is_file():
        return

    static_root = static_dir.resolve()
    assets_dir = static_root / "assets"
    if assets_dir.is_dir():
        application.mount(
            "/assets",
            StaticFiles(directory=str(assets_dir)),
            name="static-assets",
        )

    @application.get("/{full_path:path}", include_in_schema=False)
    def serve_frontend(full_path: str) -> FileResponse:
        # 接口隔离红线：/api/* 永不回落为 index.html，未匹配到路由即 404 JSON
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="接口不存在")

        candidate = _resolve_inside_static_root(static_root, full_path)
        if candidate.is_file():
            return FileResponse(candidate)

        # 其余前端路由统一回退入口 HTML，并禁止浏览器缓存旧版入口
        return FileResponse(
            index_file,
            headers={"Cache-Control": "no-cache"},
        )


def create_app(settings: Settings | None = None) -> FastAPI:
    """应用工厂：测试可注入独立 `Settings`（临时 DATA_DIR、固定口令等）。"""
    app_settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        # 启动：弱密钥告警 + 建立持久化目录 + SQLite 四表与索引
        _warn_weak_production_secrets(app_settings)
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

    # 静态前端托管必须最后挂载，确保 /api/* 与文档路由优先匹配
    _mount_static_frontend(application, app_settings)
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
