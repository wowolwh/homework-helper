"""健康检查接口：用于部署探活与前端连通性自检。"""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.auth.security import get_request_settings

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health")
def health(request: Request) -> dict[str, str]:
    settings = get_request_settings(request)
    return {"status": "ok", "ai_provider": settings.ai_provider}


__all__ = ["router"]
