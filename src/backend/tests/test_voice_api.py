"""T3.1 研发自检：语音点读缓存、ASR/问答/TTS 适配层与语音问答接口。

运行方式（在 src/backend/ 下）：
    pytest -v tests/test_foundation_and_auth.py tests/test_parent_homework_api.py \
        tests/test_kid_and_confirm_api.py tests/test_voice_api.py

覆盖 docs/Spec/T3.1-voice-and-tts-api.md 第 4 节要求的全部场景：
1. 三个语音接口的 `require_any_role` 鉴权矩阵与非法缓存键防护；
2. 单条点读 MISS → HIT、作业内容变更后新缓存、`__MOCK_TTS_FAIL__` 的 503 降级；
3. 语音问答按科目命中、未完成过滤、空作业提示、`__MOCK_UNHEARD__` 未听清兜底；
4. 无 ffmpeg 环境的安全透传与可配置 Provider 的 Settings 注入。
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import wave
from datetime import datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from app.ai import voice_providers as voice_providers_module
from app.ai.voice_base import (
    EMPTY_HOMEWORK_ANSWER,
    UNRECOGNIZED_ANSWER,
    HomeworkBrief,
    VoiceServiceError,
)
from app.ai.voice_providers import (
    DEFAULT_MOCK_QUESTION,
    MockHomeworkVoiceQA,
    MockSpeechRecognizer,
    MockSpeechSynthesizer,
    OpenAICompatibleHomeworkVoiceQA,
    OpenAICompatibleSpeechRecognizer,
    OpenAICompatibleSpeechSynthesizer,
    build_mock_tone_wav,
    build_voice_provider,
)
from app.config import Settings
from app.main import create_app
from app.models.entities import CHINA_TZ
from app.services import audio_utils, voice_service

PARENT_PASSWORD = "t31-parent-pass"
KID_ACCESS_TOKEN = "t31-kid-token"
COOKIE_SECRET = "t31-cookie-secret-0123456789abcdef"

CACHE_URL_PREFIX = "/api/kid/voice/tts-cache/"
AUDIO_QUESTION = "今天语文作业是什么？"


# --------------------------------------------------------------------------- #
# 夹具与通用辅助
# --------------------------------------------------------------------------- #
@pytest.fixture()
def app_settings(tmp_path) -> Settings:
    return Settings(
        app_env="test",
        data_dir=tmp_path / "data",
        cookie_secret=COOKIE_SECRET,
        cookie_secure=False,
        parent_password=PARENT_PASSWORD,
        kid_access_token=KID_ACCESS_TOKEN,
        ai_provider="mock",
        ai_api_key="",
    )


@pytest.fixture()
def app(app_settings: Settings):
    return create_app(app_settings)


@pytest.fixture()
def client(app):
    with TestClient(app) as test_client:
        yield test_client


def today_iso() -> str:
    return datetime.now(CHINA_TZ).date().isoformat()


def shift_days(days: int) -> str:
    return (datetime.now(CHINA_TZ).date() + timedelta(days=days)).isoformat()


def login_parent(client: TestClient) -> None:
    client.cookies.clear()
    response = client.post(
        "/api/auth/parent/login", json={"password": PARENT_PASSWORD}
    )
    assert response.status_code == 200, response.text


def activate_kid(client: TestClient) -> None:
    client.cookies.clear()
    response = client.post("/api/auth/kid/activate", json={"token": KID_ACCESS_TOKEN})
    assert response.status_code == 200, response.text


def create_homework(client: TestClient, **overrides) -> dict:
    payload = {
        "subject": "语文",
        "content": "背诵《静夜思》",
        "homework_type": "daily",
        "assigned_date": today_iso(),
        "due_date": today_iso(),
        "media_file_ids": [],
    }
    payload.update(overrides)
    response = client.post("/api/parent/homeworks", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def update_homework(client: TestClient, item_id: int, **fields) -> dict:
    payload = {
        "subject": "语文",
        "content": "朗读第 3 课",
        "assigned_date": today_iso(),
        "due_date": today_iso(),
    }
    payload.update(fields)
    response = client.put(f"/api/parent/homeworks/{item_id}", json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def reading_text(subject: str, content: str) -> str:
    return f"{subject}作业：{content}"


def cache_key_for(settings: Settings, text: str) -> str:
    raw = (
        f"{settings.ai_provider}|{settings.ai_tts_model}|"
        f"{settings.ai_tts_voice}|{text}"
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def wav_info(data: bytes) -> tuple[int, int, int, int]:
    with wave.open(io.BytesIO(data), "rb") as wav_file:
        return (
            wav_file.getnchannels(),
            wav_file.getsampwidth(),
            wav_file.getframerate(),
            wav_file.getnframes(),
        )


# --------------------------------------------------------------------------- #
# 1. 鉴权矩阵与缓存键防护
# --------------------------------------------------------------------------- #
def test_voice_endpoints_require_login(client) -> None:
    assert client.get("/api/kid/homeworks/1/tts").status_code == 401
    assert (
        client.post(
            "/api/kid/voice/ask", data={"text_question": AUDIO_QUESTION}
        ).status_code
        == 401
    )
    assert client.get(f"{CACHE_URL_PREFIX}{'a' * 64}").status_code == 401


def test_voice_endpoints_allow_kid_and_parent(client) -> None:
    login_parent(client)
    item = create_homework(client)

    activate_kid(client)
    tts = client.get(f"/api/kid/homeworks/{item['id']}/tts")
    assert tts.status_code == 200, tts.text

    ask = client.post(
        "/api/kid/voice/ask", data={"text_question": AUDIO_QUESTION}
    )
    assert ask.status_code == 200, ask.text
    audio_url = ask.json()["audio_url"]
    assert audio_url
    assert client.get(audio_url).status_code == 200

    # 家长 Cookie 同样可访问语音接口（require_any_role）
    login_parent(client)
    assert client.get(f"/api/kid/homeworks/{item['id']}/tts").status_code == 200
    assert (
        client.post(
            "/api/kid/voice/ask", data={"text_question": AUDIO_QUESTION}
        ).status_code
        == 200
    )


def test_tts_cache_key_validation_and_missing(client) -> None:
    activate_kid(client)

    assert client.get(f"{CACHE_URL_PREFIX}abc").status_code == 400
    assert client.get(f"{CACHE_URL_PREFIX}{'g' * 64}").status_code == 400
    assert client.get(f"{CACHE_URL_PREFIX}{'0' * 64}").status_code == 404

    # 编码后的路径穿越：要么被路由归一化 404，要么被正则拦截 400
    traversal = client.get(f"{CACHE_URL_PREFIX}..%2Fapp.db")
    assert traversal.status_code in (400, 404)


# --------------------------------------------------------------------------- #
# 2. 单条作业点读与内容哈希缓存
# --------------------------------------------------------------------------- #
def test_homework_tts_cache_miss_then_hit_and_invalidation(
    client, app_settings: Settings
) -> None:
    login_parent(client)
    item = create_homework(client, subject="语文", content="背诵《静夜思》")
    expected_text = reading_text("语文", "背诵《静夜思》")
    expected_key = cache_key_for(app_settings, expected_text)

    activate_kid(client)
    first = client.get(f"/api/kid/homeworks/{item['id']}/tts")
    assert first.status_code == 200, first.text
    assert first.headers["x-tts-cache"] == "MISS"
    assert first.headers["content-type"] == "audio/wav"
    assert first.content.startswith(b"RIFF")
    assert wav_info(first.content) == (1, 2, 16000, 4800)  # 16kHz 单声道 0.3s
    assert (app_settings.tts_cache_dir / f"{expected_key}.wav").is_file()

    second = client.get(f"/api/kid/homeworks/{item['id']}/tts")
    assert second.status_code == 200
    assert second.headers["x-tts-cache"] == "HIT"
    assert second.content == first.content

    # 作业内容变更 → 文本变化 → 新缓存键再次 MISS
    login_parent(client)
    update_homework(client, item["id"], subject="语文", content="朗读第 3 课")
    activate_kid(client)

    third = client.get(f"/api/kid/homeworks/{item['id']}/tts")
    assert third.status_code == 200
    assert third.headers["x-tts-cache"] == "MISS"
    new_key = cache_key_for(app_settings, reading_text("语文", "朗读第 3 课"))
    assert new_key != expected_key
    assert (app_settings.tts_cache_dir / f"{new_key}.wav").is_file()
    cached_files = sorted(app_settings.tts_cache_dir.glob("*.wav"))
    assert len(cached_files) == 2


def test_homework_tts_missing_item_returns_404(client) -> None:
    activate_kid(client)
    assert client.get("/api/kid/homeworks/999999/tts").status_code == 404


def test_homework_tts_failure_returns_503_with_fallback(client) -> None:
    login_parent(client)
    item = create_homework(client, subject="语文", content="__MOCK_TTS_FAIL__")
    activate_kid(client)

    response = client.get(f"/api/kid/homeworks/{item['id']}/tts")
    assert response.status_code == 503
    body = response.json()
    assert set(body) == {"detail", "fallback_text"}
    assert body["detail"] == "云端语音暂时不可用"
    assert body["fallback_text"] == reading_text("语文", "__MOCK_TTS_FAIL__")


# --------------------------------------------------------------------------- #
# 3. 语音问答
# --------------------------------------------------------------------------- #
def test_voice_ask_by_subject(client) -> None:
    login_parent(client)
    chinese = create_homework(client, subject="语文", content="背诵《静夜思》")
    create_homework(client, subject="数学", content="口算 20 题")

    activate_kid(client)
    response = client.post(
        "/api/kid/voice/ask", data={"text_question": AUDIO_QUESTION}
    )
    assert response.status_code == 200, response.text
    body = response.json()

    assert set(body) == {
        "recognized",
        "question_text",
        "answer_text",
        "matched_item_ids",
        "audio_url",
        "tts_fallback",
    }
    assert body["recognized"] is True
    assert body["question_text"] == AUDIO_QUESTION
    assert body["matched_item_ids"] == [chinese["id"]]
    assert body["answer_text"] == "今天语文有 1 项作业哦：背诵《静夜思》"
    assert body["tts_fallback"] is False
    assert body["audio_url"].startswith(CACHE_URL_PREFIX)
    assert len(body["audio_url"].rsplit("/", 1)[-1]) == 64

    audio = client.get(body["audio_url"])
    assert audio.status_code == 200
    assert audio.headers["content-type"] == "audio/wav"
    assert wav_info(audio.content) == (1, 2, 16000, 4800)


def test_voice_ask_unfinished_filter_excludes_confirmed_states(client) -> None:
    login_parent(client)
    pending_a = create_homework(client, subject="语文", content="朗读课文")
    pending_b = create_homework(client, subject="数学", content="口算 20 题")
    waiting = create_homework(client, subject="英语", content="跟读 Unit 2")
    completed = create_homework(client, subject="体育", content="跳绳 100 下")
    rework = create_homework(client, subject="美术", content="画一幅风景")

    activate_kid(client)
    assert (
        client.post(f"/api/kid/homeworks/{waiting['id']}/mark-done").status_code
        == 200
    )
    login_parent(client)
    assert (
        client.post(f"/api/parent/homeworks/{completed['id']}/confirm").status_code
        == 200
    )
    assert (
        client.post(f"/api/parent/homeworks/{rework['id']}/rework").status_code
        == 200
    )

    activate_kid(client)
    response = client.post(
        "/api/kid/voice/ask", data={"text_question": "我还有什么作业没写？"}
    )
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["recognized"] is True
    assert body["matched_item_ids"] == [
        pending_a["id"],
        pending_b["id"],
        rework["id"],
    ]
    assert "还有 3 项作业没写哦" in body["answer_text"]
    assert "跟读 Unit 2" not in body["answer_text"]  # waiting_confirm 已打卡
    assert "跳绳 100 下" not in body["answer_text"]  # completed 已完成


def test_voice_ask_empty_homeworks_returns_friendly_hint(client) -> None:
    activate_kid(client)
    response = client.post(
        "/api/kid/voice/ask", data={"text_question": AUDIO_QUESTION}
    )
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["recognized"] is True
    assert body["matched_item_ids"] == []
    assert body["answer_text"] == EMPTY_HOMEWORK_ANSWER
    assert body["audio_url"] is not None
    assert body["tts_fallback"] is False


def test_voice_ask_unheard_keyword(client) -> None:
    login_parent(client)
    create_homework(client)
    activate_kid(client)

    response = client.post(
        "/api/kid/voice/ask",
        data={"mock_transcript": "__MOCK_UNHEARD__"},
        files={"audio": ("ask.webm", b"fake-webm-bytes", "audio/webm")},
    )
    assert response.status_code == 200, response.text
    assert response.json() == {
        "recognized": False,
        "question_text": "",
        "answer_text": UNRECOGNIZED_ANSWER,
        "matched_item_ids": [],
        "audio_url": None,
        "tts_fallback": True,
    }


def test_voice_ask_audio_uses_mock_default_question(client) -> None:
    login_parent(client)
    chinese = create_homework(client, subject="语文", content="背诵《静夜思》")
    activate_kid(client)

    response = client.post(
        "/api/kid/voice/ask",
        files={"audio": ("ask.webm", b"fake-webm-bytes", "audio/webm")},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["recognized"] is True
    assert body["question_text"] == DEFAULT_MOCK_QUESTION
    assert body["matched_item_ids"] == [chinese["id"]]


def test_voice_ask_text_question_takes_precedence_over_audio(client) -> None:
    login_parent(client)
    math = create_homework(client, subject="数学", content="口算 20 题")
    activate_kid(client)

    response = client.post(
        "/api/kid/voice/ask",
        data={
            "text_question": "今天数学作业是什么？",
            "mock_transcript": "__MOCK_UNHEARD__",
        },
        files={"audio": ("ask.webm", b"fake-webm-bytes", "audio/webm")},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["recognized"] is True
    assert body["question_text"] == "今天数学作业是什么？"
    assert body["matched_item_ids"] == [math["id"]]


def test_voice_ask_requires_audio_or_text(client) -> None:
    activate_kid(client)

    empty_request = client.post("/api/kid/voice/ask")
    assert empty_request.status_code == 400
    assert empty_request.json() == {"detail": "请提供录音或文本问题"}

    empty_audio = client.post(
        "/api/kid/voice/ask",
        files={"audio": ("empty.webm", b"", "audio/webm")},
    )
    assert empty_audio.status_code == 400
    assert "录音文件为空" in empty_audio.json()["detail"]

    oversize = client.post(
        "/api/kid/voice/ask",
        files={
            "audio": (
                "huge.webm",
                b"\x00" * (audio_utils.MAX_AUDIO_BYTES + 1),
                "audio/webm",
            )
        },
    )
    assert oversize.status_code == 400
    assert "10MB" in oversize.json()["detail"]


def test_voice_ask_tts_failure_degrades_without_breaking_answer(client) -> None:
    login_parent(client)
    create_homework(client, subject="语文", content="__MOCK_TTS_FAIL__")
    activate_kid(client)

    response = client.post(
        "/api/kid/voice/ask", data={"text_question": AUDIO_QUESTION}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["recognized"] is True
    assert "__MOCK_TTS_FAIL__" in body["answer_text"]
    assert body["audio_url"] is None
    assert body["tts_fallback"] is True


# --------------------------------------------------------------------------- #
# 4. 音频工具与 Provider 适配层（单元自检）
# --------------------------------------------------------------------------- #
def test_audio_utils_passthrough_without_ffmpeg(monkeypatch) -> None:
    monkeypatch.setattr(audio_utils.shutil, "which", lambda _name: None)

    assert audio_utils.is_ffmpeg_available() is False
    normalized = audio_utils.normalize_audio(
        b"webm-payload", filename="record.webm", content_type="audio/webm"
    )
    assert normalized.converted is False
    assert normalized.data == b"webm-payload"
    assert normalized.mime_type == "audio/webm"
    assert normalized.filename == "record.webm"

    with pytest.raises(audio_utils.AudioValidationError):
        audio_utils.normalize_audio(b"", filename="empty.webm")
    with pytest.raises(audio_utils.AudioValidationError):
        audio_utils.normalize_audio(
            b"\x00" * (audio_utils.MAX_AUDIO_BYTES + 1), filename="huge.webm"
        )


def test_audio_utils_ffmpeg_failure_falls_back_to_passthrough(monkeypatch) -> None:
    """ffmpeg 存在但转码失败时（如损坏容器）安全透传，不抛异常。"""
    monkeypatch.setattr(
        audio_utils.shutil, "which", lambda _name: "C:/fake/ffmpeg.exe"
    )
    monkeypatch.setattr(
        audio_utils, "_convert_with_ffmpeg", lambda *_args, **_kwargs: None
    )
    normalized = audio_utils.normalize_audio(
        b"broken", filename="broken.webm", content_type="audio/webm"
    )
    assert normalized.converted is False
    assert normalized.data == b"broken"


def test_mock_tts_wav_is_valid_and_short() -> None:
    synthesizer = MockSpeechSynthesizer()
    data = asyncio.run(synthesizer.synthesize("你好呀"))
    assert wav_info(data) == (1, 2, 16000, 4800)
    assert len(data) > 44

    with pytest.raises(VoiceServiceError):
        asyncio.run(synthesizer.synthesize("__MOCK_TTS_FAIL__"))

    assert wav_info(build_mock_tone_wav()) == (1, 2, 16000, 4800)


def test_mock_asr_and_qa_rules() -> None:
    recognizer = MockSpeechRecognizer()
    assert (
        asyncio.run(
            recognizer.transcribe(
                b"audio", mime_type="audio/webm", filename="a.webm"
            )
        )
        == DEFAULT_MOCK_QUESTION
    )
    assert (
        asyncio.run(
            recognizer.transcribe(
                b"audio",
                mime_type="audio/webm",
                filename="a.webm",
                mock_transcript="今天数学作业是什么？",
            )
        )
        == "今天数学作业是什么？"
    )
    assert (
        asyncio.run(
            recognizer.transcribe(
                b"audio",
                mime_type="audio/webm",
                filename="a.webm",
                mock_transcript="__MOCK_UNHEARD__",
            )
        )
        == ""
    )

    qa = MockHomeworkVoiceQA()
    briefs = [
        HomeworkBrief(1, "语文", "朗读课文", "pending", "daily", "2026-12-06"),
        HomeworkBrief(2, "语文", "背诵古诗", "waiting_confirm", "daily", "2026-12-06"),
        HomeworkBrief(3, "数学", "口算 20 题", "rework", "daily", "2026-12-06"),
    ]
    chinese = asyncio.run(qa.answer("今天语文作业是什么？", briefs))
    assert chinese.matched_item_ids == [1, 2]
    assert "背诵古诗" in chinese.answer_text

    unfinished = asyncio.run(qa.answer("我还有什么作业没写？", briefs))
    assert unfinished.matched_item_ids == [1, 3]
    assert "还有 2 项作业没写哦" in unfinished.answer_text

    none_pending = asyncio.run(
        qa.answer(
            "我还有什么作业没写？",
            [HomeworkBrief(4, "语文", "朗读", "completed", "daily", "2026-12-06")],
        )
    )
    assert none_pending.matched_item_ids == []
    assert none_pending.answer_text == "太棒啦，今天的作业都写完啦，等爸爸妈妈确认就好~"

    no_subject = asyncio.run(qa.answer("今天英语作业是什么？", briefs))
    assert no_subject.matched_item_ids == []
    assert no_subject.answer_text == "今天没有英语作业哦，可以休息一下啦~"

    empty = asyncio.run(qa.answer("今天语文作业是什么？", []))
    assert empty.answer_text == EMPTY_HOMEWORK_ANSWER


def test_voice_provider_factory_uses_settings(tmp_path) -> None:
    mock_settings = Settings(app_env="test", ai_provider="mock")
    provider = build_voice_provider(mock_settings)
    assert isinstance(provider.asr, MockSpeechRecognizer)
    assert isinstance(provider.qa, MockHomeworkVoiceQA)
    assert isinstance(provider.tts, MockSpeechSynthesizer)

    real_settings = Settings(
        app_env="test",
        data_dir=tmp_path / "data",
        ai_provider="openai_compatible",
        ai_api_key="unit-key",
        ai_base_url="https://unit.example/v1/",
        ai_chat_model="unit-chat",
        ai_asr_model="unit-asr",
        ai_tts_model="unit-tts",
        ai_tts_voice="unit-voice",
    )
    real = build_voice_provider(real_settings)
    assert isinstance(real.asr, OpenAICompatibleSpeechRecognizer)
    assert isinstance(real.qa, OpenAICompatibleHomeworkVoiceQA)
    assert isinstance(real.tts, OpenAICompatibleSpeechSynthesizer)
    assert real.tts.audio_format == "mp3"

    # 缺 Key 时三个真实 Provider 均抛友好异常（触发上层降级）
    no_key = Settings(
        app_env="test", data_dir=tmp_path / "data2", ai_provider="dashscope", ai_api_key=""
    )
    degraded = build_voice_provider(no_key)
    with pytest.raises(VoiceServiceError):
        asyncio.run(
            degraded.asr.transcribe(b"x", mime_type="audio/wav", filename="a.wav")
        )
    with pytest.raises(VoiceServiceError):
        asyncio.run(
            degraded.qa.answer(
                "今天语文作业是什么？",
                [HomeworkBrief(1, "语文", "朗读", "pending", "daily", "2026-12-06")],
            )
        )
    with pytest.raises(VoiceServiceError):
        asyncio.run(degraded.tts.synthesize("你好"))


def test_voice_cache_key_isolated_by_provider_model_and_voice(tmp_path) -> None:
    base = Settings(app_env="test", data_dir=tmp_path / "data")
    text = "语文作业：朗读课文"
    key = voice_service.tts_cache_key(base, text)
    assert key == cache_key_for(base, text)

    other_voice = base.model_copy(update={"ai_tts_voice": "another-voice"})
    other_model = base.model_copy(update={"ai_tts_model": "another-model"})
    assert voice_service.tts_cache_key(other_voice, text) != key
    assert voice_service.tts_cache_key(other_model, text) != key


def test_voice_ai_module_has_no_hardcoded_credentials() -> None:
    """语音适配层不得出现真实模型名或密钥常量，全部来自 Settings。"""
    from pathlib import Path

    package_dir = Path(__file__).resolve().parents[1] / "app" / "ai"
    source = "\n".join(
        path.read_text(encoding="utf-8")
        for path in package_dir.glob("voice_*.py")
    ).lower()
    for forbidden in (
        "sk-",
        "qwen-",
        "cosyvoice",
        "paraformer",
        "dashscope.aliyuncs.com/compatible-mode",
    ):
        assert forbidden not in source, f"语音适配层出现了硬编码内容: {forbidden}"


# --------------------------------------------------------------------------- #
# T4.2：视觉/问答与语音（ASR/TTS）服务商分拆配置
# --------------------------------------------------------------------------- #
def _install_capturing_http(monkeypatch) -> list[dict]:
    """用假 httpx.AsyncClient 捕获真实发出的请求（URL / 头 / 载荷）。"""
    captured: list[dict] = []

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs) -> None:
            self._args = args
            self._kwargs = kwargs

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb) -> bool:
            return False

        async def post(self, url: str, **kwargs):
            captured.append(
                {
                    "url": url,
                    "headers": dict(kwargs.get("headers") or {}),
                    "json": kwargs.get("json"),
                    "data": kwargs.get("data"),
                }
            )
            if url.endswith("/audio/transcriptions"):
                return httpx.Response(200, json={"text": "今天语文作业是什么？"})
            if url.endswith("/audio/speech"):
                return httpx.Response(200, content=b"ID3-mock-mp3")
            if url.endswith("/chat/completions"):
                return httpx.Response(
                    200,
                    json={
                        "choices": [
                            {
                                "message": {
                                    "content": (
                                        '{"answer_text": "今天语文有 1 项作业哦",'
                                        ' "matched_item_ids": [1]}'
                                    )
                                }
                            }
                        ]
                    },
                )
            return httpx.Response(404)

    monkeypatch.setattr(
        voice_providers_module.httpx, "AsyncClient", _FakeAsyncClient
    )
    return captured


def _split_voice_settings(tmp_path, **overrides) -> Settings:
    payload = {
        "app_env": "test",
        "data_dir": tmp_path / "data",
        "ai_provider": "openai_compatible",
        "ai_api_key": "main-key",
        "ai_base_url": "https://main.example/v1",
        "ai_voice_api_key": "voice-key",
        "ai_voice_base_url": "https://voice.example/v1",
        "ai_chat_model": "chat-model",
        "ai_asr_model": "asr-model",
        "ai_tts_model": "tts-model",
        "ai_tts_voice": "tts-voice",
    }
    payload.update(overrides)
    return Settings(**payload)


def test_effective_voice_config_falls_back_to_primary(tmp_path) -> None:
    settings = _split_voice_settings(
        tmp_path,
        ai_api_key=" main-key ",
        ai_base_url=" https://main.example/v1/ ",
        ai_voice_api_key="",
        ai_voice_base_url="",
    )
    assert settings.effective_voice_api_key == "main-key"
    assert settings.effective_voice_base_url == "https://main.example/v1/"

    # 纯空白同样视为“留空”，回退主配置
    whitespace = _split_voice_settings(
        tmp_path,
        ai_api_key="main-key",
        ai_base_url="https://main.example/v1",
        ai_voice_api_key="   ",
        ai_voice_base_url="  ",
    )
    assert whitespace.effective_voice_api_key == "main-key"
    assert whitespace.effective_voice_base_url == "https://main.example/v1"

    # 只配置了语音 Base URL（如免费 ASR 网关），Key 仍可单独回退
    mixed = _split_voice_settings(
        tmp_path,
        ai_voice_base_url="https://voice.example/v1",
        ai_voice_api_key="",
    )
    assert mixed.effective_voice_base_url == "https://voice.example/v1"
    assert mixed.effective_voice_api_key == "main-key"


def test_effective_voice_config_prefers_explicit_values(tmp_path) -> None:
    settings = _split_voice_settings(
        tmp_path,
        ai_api_key="main-key",
        ai_base_url="https://main.example/v1",
        ai_voice_api_key=" voice-key ",
        ai_voice_base_url=" https://voice.example/v1/ ",
    )
    assert settings.effective_voice_api_key == "voice-key"
    assert settings.effective_voice_base_url == "https://voice.example/v1/"


def test_voice_split_routes_asr_tts_to_voice_and_qa_to_primary(
    tmp_path, monkeypatch
) -> None:
    captured = _install_capturing_http(monkeypatch)
    provider = build_voice_provider(_split_voice_settings(tmp_path))

    text = asyncio.run(
        provider.asr.transcribe(
            b"audio-bytes", mime_type="audio/wav", filename="ask.wav"
        )
    )
    assert text == "今天语文作业是什么？"

    audio = asyncio.run(provider.tts.synthesize("你好"))
    assert audio == b"ID3-mock-mp3"

    qa = asyncio.run(
        provider.qa.answer(
            "今天语文作业是什么？",
            [HomeworkBrief(1, "语文", "朗读课文", "pending", "daily", "2026-12-07")],
        )
    )
    assert qa.matched_item_ids == [1]

    assert [call["url"] for call in captured] == [
        "https://voice.example/v1/audio/transcriptions",
        "https://voice.example/v1/audio/speech",
        "https://main.example/v1/chat/completions",
    ]
    # ASR / TTS 使用语音独立 Key，QA 使用主 Key
    assert captured[0]["headers"]["Authorization"] == "Bearer voice-key"
    assert captured[1]["headers"]["Authorization"] == "Bearer voice-key"
    assert captured[2]["headers"]["Authorization"] == "Bearer main-key"

    # 模型名同样按各自配置注入，未发生串用
    assert captured[0]["data"]["model"] == "asr-model"
    assert captured[1]["json"]["model"] == "tts-model"
    assert captured[1]["json"]["voice"] == "tts-voice"
    assert captured[1]["json"]["input"] == "你好"
    assert captured[2]["json"]["model"] == "chat-model"


def test_voice_config_falls_back_to_primary_endpoint_when_voice_blank(
    tmp_path, monkeypatch
) -> None:
    captured = _install_capturing_http(monkeypatch)
    provider = build_voice_provider(
        _split_voice_settings(
            tmp_path, ai_voice_api_key="", ai_voice_base_url=""
        )
    )

    asyncio.run(
        provider.asr.transcribe(
            b"audio-bytes", mime_type="audio/wav", filename="ask.wav"
        )
    )
    asyncio.run(provider.tts.synthesize("你好"))

    assert [call["url"] for call in captured] == [
        "https://main.example/v1/audio/transcriptions",
        "https://main.example/v1/audio/speech",
    ]
    assert (
        captured[0]["headers"]["Authorization"] == "Bearer main-key"
    )
    assert (
        captured[1]["headers"]["Authorization"] == "Bearer main-key"
    )


def test_env_example_declares_voice_split_keys() -> None:
    from pathlib import Path

    content = (
        Path(__file__).resolve().parents[2] / ".env.example"
    ).read_text(encoding="utf-8")
    assert "AI_VOICE_BASE_URL=" in content
    assert "AI_VOICE_API_KEY=" in content
    assert "留空自动复用" in content
