"""孩子端语音点读与自然语音问答接口（FN-005 / FN-006）。

鉴权口径：全部路由挂载 `require_any_role` —— 未登录返回 `401`，
孩子平板与家长 Cookie 均可访问。
"""

from __future__ import annotations

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse, JSONResponse, Response

from app.ai.voice_base import VoiceServiceError
from app.auth.security import get_request_settings, require_any_role
from app.db import session_scope
from app.schemas.voice import TtsFallbackOut, VoiceAskOut
from app.services import audio_utils, voice_service

router = APIRouter(prefix="/api/kid", tags=["kid-voice"])


@router.get(
    "/homeworks/{item_id}/tts",
    summary="单条作业点读（内容哈希缓存，X-TTS-Cache: HIT/MISS）",
    responses={503: {"model": TtsFallbackOut, "description": "TTS 不可用，降级本地朗读"}},
)
async def read_homework_tts(
    item_id: int,
    request: Request,
    _role: str = Depends(require_any_role),
) -> Response:
    settings = get_request_settings(request)

    with session_scope() as session:
        item = voice_service.load_homework_item(session, item_id)
        reading_text = voice_service.reading_text_for_item(item)

    try:
        cached = await voice_service.ensure_tts_audio(settings, reading_text)
    except VoiceServiceError:
        payload = TtsFallbackOut(
            detail=voice_service.TTS_UNAVAILABLE_DETAIL,
            fallback_text=reading_text,
        )
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=payload.model_dump(),
        )

    return FileResponse(
        cached.path,
        media_type=cached.content_type,
        headers={
            "X-TTS-Cache": "HIT" if cached.cache_hit else "MISS",
            "Cache-Control": "private, max-age=86400",
        },
    )


@router.post(
    "/voice/ask",
    response_model=VoiceAskOut,
    summary="自然语音提问（录音或文本）→ 口语回答 + 命中作业 + 回答语音",
)
async def ask_voice(
    request: Request,
    audio: UploadFile | None = File(default=None),
    text_question: str | None = Form(default=None),
    mock_transcript: str | None = Form(default=None),
    _role: str = Depends(require_any_role),
) -> VoiceAskOut:
    settings = get_request_settings(request)
    question = (text_question or "").strip()

    audio_bytes: bytes | None = None
    audio_filename = ""
    audio_mime: str | None = None
    if not question:
        if audio is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="请提供录音或文本问题",
            )
        audio_bytes = await audio.read()
        audio_filename = audio.filename or ""
        audio_mime = audio.content_type

    try:
        payload = await voice_service.run_voice_ask(
            settings,
            text_question=question or None,
            audio=audio_bytes,
            audio_filename=audio_filename,
            audio_mime=audio_mime,
            mock_transcript=(mock_transcript or "").strip() or None,
        )
    except audio_utils.AudioValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc

    return VoiceAskOut.model_validate(payload)


@router.get(
    "/voice/tts-cache/{cache_key}",
    summary="读取 TTS 缓存音频流（严格校验 64 位十六进制键）",
)
def read_tts_cache(
    cache_key: str,
    request: Request,
    _role: str = Depends(require_any_role),
) -> FileResponse:
    if not voice_service.is_valid_cache_key(cache_key):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="非法的语音缓存键"
        )

    settings = get_request_settings(request)
    cached = voice_service.find_cached_tts(settings, cache_key)
    if cached is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="语音缓存不存在"
        )

    return FileResponse(
        cached.path,
        media_type=cached.content_type,
        headers={"Cache-Control": "private, max-age=86400"},
    )


__all__ = ["router"]
