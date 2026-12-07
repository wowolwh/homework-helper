"""应用配置中心。

所有可变配置统一从环境变量 / `src/.env` 注入，严禁在代码中硬编码密钥、
模型名或服务地址（参见 docs/facts/technical-solution.md 第 2 节）。
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# src/ 目录（本文件位于 src/backend/app/config.py）
SRC_DIR = Path(__file__).resolve().parents[2]

# 容器内默认静态前端目录：仅当该目录真实存在时才启用静态托管
DEFAULT_STATIC_DIR = Path("/app/static")

#: 生产环境启动时需要提醒替换的模板默认弱密钥（环境变量名 → 字段名/默认值）
DEFAULT_WEAK_SECRETS: dict[str, tuple[str, str]] = {
    "COOKIE_SECRET": ("cookie_secret", "change-me-to-random-32-chars"),
    "PARENT_PASSWORD": ("parent_password", "123456"),
    "KID_ACCESS_TOKEN": ("kid_access_token", "change-me-kid-token"),
}

# 家长设置口令后签发的会话 Cookie 有效期：30 天
PARENT_SESSION_MAX_AGE = 30 * 24 * 60 * 60
# 孩子平板通过配对 Token 激活后的会话 Cookie 有效期：365 天
KID_SESSION_MAX_AGE = 365 * 24 * 60 * 60


class Settings(BaseSettings):
    """运行时配置。优先级：显式入参 > 系统环境变量 > src/.env > 默认值。"""

    model_config = SettingsConfigDict(
        env_file=(SRC_DIR / ".env", ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ---------- 运行环境 ----------
    app_env: Literal["development", "test", "production"] = "development"

    # ---------- 数据与文件存储 ----------
    data_dir: Path = Path("./data")
    # 静态前端目录：容器内 /app/static；本地开发留空即不启用静态托管
    static_dir: Path | None = None

    # ---------- 鉴权 ----------
    cookie_secret: str = "change-me-to-random-32-chars"
    cookie_secure: bool = False
    parent_password: str = "123456"
    kid_access_token: str = "change-me-kid-token"

    # ---------- AI 与语音服务适配层 ----------
    ai_provider: Literal["mock", "dashscope", "openai_compatible"] = "mock"
    ai_api_key: str = ""
    ai_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    ai_vision_model: str = "qwen-vl-plus"
    ai_chat_model: str = "qwen-plus"
    ai_asr_model: str = "paraformer-realtime-v2"
    ai_tts_model: str = "cosyvoice-v2"
    ai_tts_voice: str = "longxiaochun"

    # ---------- 语音（ASR/TTS）独立服务商（可选，留空自动回退主配置） ----------
    ai_voice_base_url: str = ""
    ai_voice_api_key: str = ""

    # ---------- 登录限流 ----------
    login_max_failures: int = Field(default=5, ge=1)
    login_failure_window_seconds: int = Field(default=300, ge=1)

    @field_validator("data_dir", mode="after")
    @classmethod
    def _resolve_data_dir(cls, value: Path) -> Path:
        """相对路径以 src/ 为基准解析，避免受启动工作目录影响。"""
        return value if value.is_absolute() else (SRC_DIR / value).resolve()

    @field_validator("static_dir", mode="before")
    @classmethod
    def _blank_static_dir_means_disabled(cls, value: object) -> object:
        """`.env` 中 `STATIC_DIR=` 留空视为未设置，避免被解析成当前目录。"""
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("static_dir", mode="after")
    @classmethod
    def _resolve_static_dir(cls, value: Path | None) -> Path | None:
        """显式配置按 src/ 解析；未设置时探测容器内 `/app/static`。

        本地开发（`vite dev`）不存在该目录时静默返回 `None`，不启用静态托管，
        因此完全不影响开发模式与既有测试。
        """
        if value is None:
            return DEFAULT_STATIC_DIR if DEFAULT_STATIC_DIR.is_dir() else None
        return value if value.is_absolute() else (SRC_DIR / value).resolve()

    @property
    def db_path(self) -> Path:
        return self.data_dir / "db" / "app.db"

    @property
    def database_url(self) -> str:
        return f"sqlite:///{self.db_path.as_posix()}"

    @property
    def db_dir(self) -> Path:
        return self.data_dir / "db"

    @property
    def uploads_images_dir(self) -> Path:
        return self.data_dir / "uploads" / "images"

    @property
    def tts_cache_dir(self) -> Path:
        return self.data_dir / "cache" / "tts"

    @property
    def effective_voice_base_url(self) -> str:
        """语音（ASR/TTS）Base URL：优先 `AI_VOICE_BASE_URL`，留空回退 `AI_BASE_URL`。"""
        return self.ai_voice_base_url.strip() or self.ai_base_url.strip()

    @property
    def effective_voice_api_key(self) -> str:
        """语音（ASR/TTS）API Key：优先 `AI_VOICE_API_KEY`，留空回退 `AI_API_KEY`。"""
        return self.ai_voice_api_key.strip() or self.ai_api_key.strip()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """进程内单例配置（测试可直接构造 Settings 或调用 cache_clear()）。"""
    return Settings()


__all__ = [
    "DEFAULT_STATIC_DIR",
    "DEFAULT_WEAK_SECRETS",
    "KID_SESSION_MAX_AGE",
    "PARENT_SESSION_MAX_AGE",
    "SRC_DIR",
    "Settings",
    "get_settings",
]
