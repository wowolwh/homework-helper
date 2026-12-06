"""双角色 HMAC 签名 Cookie 鉴权与登录失败限流。

契约（见 docs/Spec/T1.1-backend-foundation.md 3.3）：
- Cookie 名固定 `hh_session`，`httponly=True`，`samesite="lax"`，`secure=settings.cookie_secure`；
- 载荷为 Base64(JSON) `{"role": "parent"|"kid", "exp": <unix_ts>}`，使用 `COOKIE_SECRET`
  做 HMAC-SHA256 签名，校验时使用 `hmac.compare_digest` 并检查过期。
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import threading
import time
from typing import Any

from fastapi import HTTPException, Request, Response, status

from app.config import KID_SESSION_MAX_AGE, PARENT_SESSION_MAX_AGE, Settings, get_settings

SESSION_COOKIE_NAME = "hh_session"

ROLE_PARENT = "parent"
ROLE_KID = "kid"
VALID_ROLES = frozenset({ROLE_PARENT, ROLE_KID})


# --------------------------------------------------------------------------- #
# 会话令牌：Base64(JSON) + HMAC-SHA256 签名
# --------------------------------------------------------------------------- #
def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


def _sign(payload_b64: str, secret: str) -> str:
    return hmac.new(
        secret.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256
    ).hexdigest()


def create_session_token(role: str, secret: str, max_age_seconds: int) -> str:
    """生成签名会话令牌（含过期时间戳）。"""
    if role not in VALID_ROLES:
        raise ValueError(f"不支持的角色: {role!r}")
    payload = {"role": role, "exp": int(time.time()) + int(max_age_seconds)}
    payload_b64 = _b64encode(
        json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    )
    return f"{payload_b64}.{_sign(payload_b64, secret)}"


def verify_session_token(token: str | None, secret: str) -> str | None:
    """校验签名与有效期，通过则返回角色名，否则返回 None。"""
    if not token:
        return None

    payload_b64, separator, signature = token.partition(".")
    if not separator or not payload_b64 or not signature:
        return None

    expected = _sign(payload_b64, secret)
    if not hmac.compare_digest(expected, signature):
        return None

    try:
        payload: Any = json.loads(_b64decode(payload_b64))
    except (binascii.Error, ValueError, UnicodeDecodeError):
        return None

    if not isinstance(payload, dict):
        return None

    role = payload.get("role")
    exp = payload.get("exp")
    if role not in VALID_ROLES or not isinstance(exp, int) or isinstance(exp, bool):
        return None
    if exp <= int(time.time()):
        return None

    return role


# --------------------------------------------------------------------------- #
# 同 IP 登录失败限流：5 分钟窗口内连续失败 >= 5 次即锁定
# --------------------------------------------------------------------------- #
class LoginRateLimiter:
    """进程内滑动窗口限流器（单家庭部署规模足够，无需外部存储）。"""

    def __init__(self, max_failures: int = 5, window_seconds: int = 300) -> None:
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self._failures: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> list[float]:
        threshold = now - self.window_seconds
        kept = [ts for ts in self._failures.get(key, []) if ts > threshold]
        if kept:
            self._failures[key] = kept
        else:
            self._failures.pop(key, None)
        return kept

    def is_blocked(self, key: str, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        with self._lock:
            return len(self._prune(key, now)) >= self.max_failures

    def register_failure(self, key: str, now: float | None = None) -> int:
        now = time.time() if now is None else now
        with self._lock:
            failures = self._prune(key, now)
            failures.append(now)
            self._failures[key] = failures
            return len(failures)

    def reset(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._failures.clear()


# --------------------------------------------------------------------------- #
# 请求上下文辅助：配置 / 限流器 / 客户端标识 / 当前角色
# --------------------------------------------------------------------------- #
def get_request_settings(request: Request) -> Settings:
    settings = getattr(request.app.state, "settings", None)
    return settings if isinstance(settings, Settings) else get_settings()


def get_rate_limiter(request: Request) -> LoginRateLimiter:
    limiter = getattr(request.app.state, "login_rate_limiter", None)
    if isinstance(limiter, LoginRateLimiter):
        return limiter
    return LoginRateLimiter()


def get_client_key(request: Request) -> str:
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def read_session_role(request: Request) -> str | None:
    settings = get_request_settings(request)
    return verify_session_token(
        request.cookies.get(SESSION_COOKIE_NAME), settings.cookie_secret
    )


# --------------------------------------------------------------------------- #
# FastAPI 依赖守卫
# --------------------------------------------------------------------------- #
def require_parent(request: Request) -> str:
    """仅家长角色放行：未登录 401，孩子角色 403。"""
    role = read_session_role(request)
    if role is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="未登录"
        )
    if role != ROLE_PARENT:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="需要家长权限"
        )
    return role


def require_any_role(request: Request) -> str:
    """家长或孩子角色均放行：未登录 401。"""
    role = read_session_role(request)
    if role is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="未登录"
        )
    return role


# --------------------------------------------------------------------------- #
# Cookie 下发 / 清除
# --------------------------------------------------------------------------- #
def _session_max_age(role: str) -> int:
    return KID_SESSION_MAX_AGE if role == ROLE_KID else PARENT_SESSION_MAX_AGE


def set_session_cookie(response: Response, role: str, settings: Settings) -> str:
    """种入 `hh_session` 会话 Cookie，返回令牌明文（便于测试与调试）。"""
    max_age = _session_max_age(role)
    token = create_session_token(role, settings.cookie_secret, max_age)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=max_age,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )
    return token


def clear_session_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
    )


def constant_time_equals(candidate: str, expected: str) -> bool:
    """常量时间字符串比对（口令 / Token 校验统一入口）。"""
    return hmac.compare_digest(
        candidate.encode("utf-8"), expected.encode("utf-8")
    )


__all__ = [
    "KID_SESSION_MAX_AGE",
    "PARENT_SESSION_MAX_AGE",
    "ROLE_KID",
    "ROLE_PARENT",
    "SESSION_COOKIE_NAME",
    "LoginRateLimiter",
    "clear_session_cookie",
    "constant_time_equals",
    "create_session_token",
    "get_client_key",
    "get_rate_limiter",
    "get_request_settings",
    "read_session_role",
    "require_any_role",
    "require_parent",
    "set_session_cookie",
    "verify_session_token",
]
