"""孩子端语音问答与点读的响应 DTO。

契约来源：docs/Spec/T3.1-voice-and-tts-api.md 3.3。
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class VoiceAskOut(BaseModel):
    """`POST /api/kid/voice/ask` 响应。"""

    recognized: bool
    question_text: str
    answer_text: str
    matched_item_ids: list[int] = Field(default_factory=list)
    audio_url: str | None = None
    tts_fallback: bool = False


class TtsFallbackOut(BaseModel):
    """TTS 失败时的 503 降级载荷（前端据此改用浏览器本地朗读）。"""

    detail: str
    fallback_text: str


__all__ = ["TtsFallbackOut", "VoiceAskOut"]
