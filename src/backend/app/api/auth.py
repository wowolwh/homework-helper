"""鉴权相关路由：家长口令登录/登出、当前角色、孩子平板配对激活。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel

from app.auth import security
from app.auth.security import ROLE_KID, ROLE_PARENT

router = APIRouter(prefix="/api", tags=["auth"])


class ParentLoginRequest(BaseModel):
    password: str


class KidActivateRequest(BaseModel):
    token: str


@router.post("/auth/parent/login")
def parent_login(
    payload: ParentLoginRequest, request: Request, response: Response
) -> dict[str, object]:
    """家长口令登录：成功种入 30 天 parent Cookie，失败按 IP 限流。"""
    settings = security.get_request_settings(request)
    limiter = security.get_rate_limiter(request)
    client_key = security.get_client_key(request)

    if limiter.is_blocked(client_key):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="尝试次数过多，请稍后再试",
        )

    if not security.constant_time_equals(payload.password, settings.parent_password):
        limiter.register_failure(client_key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="口令错误"
        )

    limiter.reset(client_key)
    security.set_session_cookie(response, ROLE_PARENT, settings)
    return {"authenticated": True, "role": ROLE_PARENT}


@router.post("/auth/parent/logout")
def parent_logout(request: Request, response: Response) -> dict[str, object]:
    """退出登录：清除 `hh_session` Cookie。"""
    settings = security.get_request_settings(request)
    security.clear_session_cookie(response, settings)
    return {"authenticated": False}


@router.get("/auth/me")
def read_current_session(request: Request) -> dict[str, object]:
    """返回当前会话角色；未登录同样返回 200，便于前端做路由守卫。"""
    role = security.read_session_role(request)
    return {"authenticated": role is not None, "role": role}


@router.post("/auth/kid/activate")
def kid_activate(
    payload: KidActivateRequest, request: Request, response: Response
) -> dict[str, object]:
    """孩子平板配对激活：Token 校验通过种入 365 天 kid Cookie。"""
    settings = security.get_request_settings(request)
    if not security.constant_time_equals(payload.token, settings.kid_access_token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="配对口令无效"
        )

    security.set_session_cookie(response, ROLE_KID, settings)
    return {"authenticated": True, "role": ROLE_KID}


@router.get("/parent/kid-pairing")
def read_kid_pairing(
    request: Request, _role: str = Depends(security.require_parent)
) -> dict[str, str]:
    """家长端获取平板配对 Token 与直达链接（仅家长角色可读）。"""
    settings = security.get_request_settings(request)
    token = settings.kid_access_token
    return {"token": token, "pairing_path": f"/kid?token={token}"}


__all__ = ["router"]
