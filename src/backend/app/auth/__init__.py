"""鉴权层：双角色签名 Cookie、登录限流与守卫依赖。"""

from app.auth.security import (
    ROLE_KID,
    ROLE_PARENT,
    SESSION_COOKIE_NAME,
    LoginRateLimiter,
    clear_session_cookie,
    create_session_token,
    require_any_role,
    require_parent,
    set_session_cookie,
    verify_session_token,
)

__all__ = [
    "ROLE_KID",
    "ROLE_PARENT",
    "SESSION_COOKIE_NAME",
    "LoginRateLimiter",
    "clear_session_cookie",
    "create_session_token",
    "require_any_role",
    "require_parent",
    "set_session_cookie",
    "verify_session_token",
]
