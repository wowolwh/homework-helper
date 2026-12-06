"""语音服务编排：TTS 内容哈希缓存、单条点读与语音问答流程。

缓存契约（docs/Spec/T3.1-voice-and-tts-api.md 3.3）：
`cache_key = sha256(f"{ai_provider}|{ai_tts_model}|{ai_tts_voice}|{text}")`，
落盘于 `{DATA_DIR}/cache/tts/{cache_key}.{mp3|wav}`；作业文本或 Provider/模型/音色
任一变化都会自然产生新键，无需失效逻辑。
"""

from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.ai.voice_base import (
    UNRECOGNIZED_ANSWER,
    HomeworkBrief,
    SpeechSynthesizer,
    VoiceServiceError,
)
from app.ai.voice_providers import build_voice_provider
from app.config import Settings
from app.db import session_scope
from app.models.entities import HomeworkItem
from app.services import audio_utils, homework_service

CACHE_KEY_PATTERN = re.compile(r"^[0-9a-f]{64}$")
TTS_UNAVAILABLE_DETAIL = "云端语音暂时不可用"

#: 缓存查找顺序（先 mp3 后 wav），与 Provider 的 audio_format 对齐
_CACHE_EXTENSIONS: tuple[tuple[str, str], ...] = (
    ("mp3", "audio/mpeg"),
    ("wav", "audio/wav"),
)


@dataclass(frozen=True, slots=True)
class CachedTts:
    """一次点读/问答所需的缓存音频定位结果。"""

    cache_key: str
    path: Path
    content_type: str
    cache_hit: bool


def tts_cache_key(settings: Settings, text: str) -> str:
    """按固定公式计算 TTS 内容哈希键。"""
    raw = (
        f"{settings.ai_provider}|{settings.ai_tts_model}|"
        f"{settings.ai_tts_voice}|{text}"
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def is_valid_cache_key(cache_key: str) -> bool:
    """严格校验 64 位小写十六进制，阻断路径穿越。"""
    return bool(CACHE_KEY_PATTERN.match(cache_key or ""))


def find_cached_tts(settings: Settings, cache_key: str) -> CachedTts | None:
    """只读查找既有缓存（不触发合成）。"""
    if not is_valid_cache_key(cache_key):
        return None
    for extension, content_type in _CACHE_EXTENSIONS:
        path = settings.tts_cache_dir / f"{cache_key}.{extension}"
        if path.is_file():
            return CachedTts(cache_key, path, content_type, cache_hit=True)
    return None


async def ensure_tts_audio(
    settings: Settings,
    text: str,
    *,
    synthesizer: SpeechSynthesizer | None = None,
) -> CachedTts:
    """命中缓存直接返回；否则合成并原子落盘（`cache_hit=False`）。"""
    cache_key = tts_cache_key(settings, text)
    cached = find_cached_tts(settings, cache_key)
    if cached is not None:
        return cached

    active_synthesizer = synthesizer or build_voice_provider(settings).tts
    audio_bytes = await active_synthesizer.synthesize(text)
    if not audio_bytes:
        raise VoiceServiceError("语音合成服务未返回音频")

    extension = active_synthesizer.audio_format or "wav"
    content_type = active_synthesizer.content_type or (
        "audio/mpeg" if extension == "mp3" else "audio/wav"
    )

    settings.tts_cache_dir.mkdir(parents=True, exist_ok=True)
    target = settings.tts_cache_dir / f"{cache_key}.{extension}"
    temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_bytes(audio_bytes)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)

    return CachedTts(cache_key, target, content_type, cache_hit=False)


def reading_text_for_item(item: HomeworkItem) -> str:
    """单条点读文本：`{科目}作业：{内容}`。"""
    return f"{item.subject}作业：{item.content}"


def load_homework_item(session: Session, item_id: int) -> HomeworkItem:
    item = session.get(HomeworkItem, item_id)
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="作业不存在"
        )
    return item


def _to_brief(item: HomeworkItem) -> HomeworkBrief:
    return HomeworkBrief(
        id=item.id,
        subject=item.subject,
        content=item.content,
        status=item.status,
        homework_type=item.homework_type,
        due_date=item.due_date,
    )


def _unrecognized_payload() -> dict[str, Any]:
    return {
        "recognized": False,
        "question_text": "",
        "answer_text": UNRECOGNIZED_ANSWER,
        "matched_item_ids": [],
        "audio_url": None,
        "tts_fallback": True,
    }


async def run_voice_ask(
    settings: Settings,
    *,
    text_question: str | None = None,
    audio: bytes | None = None,
    audio_filename: str = "",
    audio_mime: str | None = None,
    mock_transcript: str | None = None,
) -> dict[str, Any]:
    """语音问答全流程：识别 → 实时查作业 → 口语回答 → TTS 缓存。

    - ASR 失败或未听清：返回 `recognized=false` 的温和提示（不抛 5xx）；
    - TTS 失败：问答结果照常返回，仅 `audio_url=null`、`tts_fallback=true`。
    """
    providers = build_voice_provider(settings)

    question_text = (text_question or "").strip()
    if not question_text:
        if audio is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="请提供录音或文本问题",
            )
        normalized = audio_utils.normalize_audio(
            audio, filename=audio_filename, content_type=audio_mime
        )
        try:
            question_text = (
                await providers.asr.transcribe(
                    normalized.data,
                    mime_type=normalized.mime_type,
                    filename=normalized.filename,
                    mock_transcript=mock_transcript,
                )
            ).strip()
        except VoiceServiceError:
            return _unrecognized_payload()

    if not question_text:
        return _unrecognized_payload()

    with session_scope() as session:
        items = homework_service._query_visible_items(  # noqa: SLF001 - SPEC 指定复用
            session, homework_service.today_date_str()
        )
        briefs = [_to_brief(item) for item in items]

    answer = await providers.qa.answer(question_text, briefs)

    audio_url: str | None = None
    tts_fallback = True
    try:
        cached = await ensure_tts_audio(
            settings, answer.answer_text, synthesizer=providers.tts
        )
    except VoiceServiceError:
        cached = None
    if cached is not None:
        audio_url = f"/api/kid/voice/tts-cache/{cached.cache_key}"
        tts_fallback = False

    return {
        "recognized": True,
        "question_text": question_text,
        "answer_text": answer.answer_text,
        "matched_item_ids": answer.matched_item_ids,
        "audio_url": audio_url,
        "tts_fallback": tts_fallback,
    }


__all__ = [
    "CACHE_KEY_PATTERN",
    "CachedTts",
    "TTS_UNAVAILABLE_DETAIL",
    "ensure_tts_audio",
    "find_cached_tts",
    "is_valid_cache_key",
    "load_homework_item",
    "reading_text_for_item",
    "run_voice_ask",
    "tts_cache_key",
]
