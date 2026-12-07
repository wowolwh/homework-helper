"""语音 Provider 实现：内置无 Key `mock` 与可配置 OpenAI 兼容实现。

所有服务地址、API Key、模型名与音色均来自 `Settings`
（`ai_provider` / `ai_api_key` / `ai_base_url` / `ai_chat_model` /
`ai_asr_model` / `ai_tts_model` / `ai_tts_voice`），代码内不出现真实密钥或
厂商模型常量（docs/Spec/T3.1-voice-and-tts-api.md 3.2）。
"""

from __future__ import annotations

import io
import json
import math
import re
import struct
import wave
from dataclasses import dataclass
from typing import Any

import httpx

from app.ai.voice_base import (
    EMPTY_HOMEWORK_ANSWER,
    HomeworkBrief,
    HomeworkVoiceQA,
    SpeechRecognizer,
    SpeechSynthesizer,
    VoiceQAAnswer,
    VoiceServiceError,
)
from app.config import Settings

# --------------------------------------------------------------------------- #
# 通用常量（与具体厂商无关）
# --------------------------------------------------------------------------- #
REQUEST_TIMEOUT_SECONDS = 60.0
MAX_MATCHED_ITEMS = 10
MAX_ANSWER_CONTENT_ITEMS = 5

DEFAULT_MOCK_QUESTION = "今天语文作业是什么？"
MOCK_UNHEARD_KEYWORD = "__MOCK_UNHEARD__"
MOCK_TTS_FAIL_KEYWORD = "__MOCK_TTS_FAIL__"

MOCK_TTS_SAMPLE_RATE = 16000
MOCK_TTS_DURATION_SECONDS = 0.3
MOCK_TTS_FREQUENCY_HZ = 660.0
MOCK_TTS_VOLUME = 0.18
MOCK_TTS_FADE_SECONDS = 0.03

SUBJECT_KEYWORDS: tuple[str, ...] = ("语文", "数学", "英语", "体育", "美术", "科学", "音乐")
UNFINISHED_KEYWORDS: tuple[str, ...] = ("还没", "没写", "没做", "剩下")
UNFINISHED_STATUSES = frozenset({"pending", "rework"})

_JSON_FENCE_PATTERN = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)


# --------------------------------------------------------------------------- #
# mock：无 Key 本地模式
# --------------------------------------------------------------------------- #
class MockSpeechRecognizer(SpeechRecognizer):
    """固定可复现的 ASR：显式传入 `mock_transcript` 时按约定返回。"""

    async def transcribe(
        self,
        audio: bytes,
        *,
        mime_type: str,
        filename: str,
        mock_transcript: str | None = None,
    ) -> str:
        if mock_transcript is not None:
            cleaned = mock_transcript.strip()
            if cleaned == MOCK_UNHEARD_KEYWORD:
                return ""
            if cleaned:
                return cleaned
        return DEFAULT_MOCK_QUESTION


class MockHomeworkVoiceQA(HomeworkVoiceQA):
    """基于实时作业列表的规则问答，覆盖科目与“还没写完”两类常见问法。"""

    async def answer(
        self, question_text: str, homeworks: list[HomeworkBrief]
    ) -> VoiceQAAnswer:
        if not homeworks:
            return VoiceQAAnswer(EMPTY_HOMEWORK_ANSWER, [])

        subject = _detect_subject(question_text)
        asks_unfinished = _asks_unfinished(question_text)

        matched = list(homeworks)
        if subject:
            matched = [item for item in matched if item.subject == subject]
        if asks_unfinished:
            matched = [
                item for item in matched if item.status in UNFINISHED_STATUSES
            ]

        if not matched:
            return VoiceQAAnswer(
                _no_match_answer(subject, asks_unfinished), []
            )

        matched_ids = [item.id for item in matched]
        if subject:
            contents = "；".join(
                item.content for item in matched[:MAX_ANSWER_CONTENT_ITEMS]
            )
            answer_text = f"今天{subject}有 {len(matched)} 项作业哦：{contents}"
        elif asks_unfinished:
            parts = "；".join(
                f"{item.subject}：{item.content}"
                for item in matched[:MAX_ANSWER_CONTENT_ITEMS]
            )
            answer_text = f"还有 {len(matched)} 项作业没写哦：{parts}，加油~"
        else:
            parts = "；".join(
                f"{item.subject}：{item.content}"
                for item in matched[:MAX_ANSWER_CONTENT_ITEMS]
            )
            answer_text = f"今天一共有 {len(matched)} 项作业哦：{parts}"
        return VoiceQAAnswer(answer_text, matched_ids[:MAX_MATCHED_ITEMS])


class MockSpeechSynthesizer(SpeechSynthesizer):
    """用标准库 `wave` 生成 0.3 秒柔和正弦提示音，WAV 可直接被浏览器播放。"""

    audio_format = "wav"
    content_type = "audio/wav"

    async def synthesize(self, text: str) -> bytes:
        if MOCK_TTS_FAIL_KEYWORD in (text or ""):
            raise VoiceServiceError("mock 语音合成失败（测试关键词触发）")
        return build_mock_tone_wav()


def build_mock_tone_wav(
    *,
    sample_rate: int = MOCK_TTS_SAMPLE_RATE,
    duration_seconds: float = MOCK_TTS_DURATION_SECONDS,
    frequency_hz: float = MOCK_TTS_FREQUENCY_HZ,
    volume: float = MOCK_TTS_VOLUME,
    fade_seconds: float = MOCK_TTS_FADE_SECONDS,
) -> bytes:
    """生成单声道 16-bit PCM 正弦提示音 WAV 字节（带淡入淡出，听感柔和）。"""
    frame_count = max(1, int(duration_seconds * sample_rate))
    fade_frames = max(1, int(fade_seconds * sample_rate))
    frames = bytearray()
    for index in range(frame_count):
        envelope = min(
            1.0,
            index / fade_frames,
            (frame_count - index) / fade_frames,
        )
        sample = volume * envelope * math.sin(
            2 * math.pi * frequency_hz * index / sample_rate
        )
        frames.extend(struct.pack("<h", int(sample * 32767)))

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(bytes(frames))
    return buffer.getvalue()


def _detect_subject(question_text: str) -> str | None:
    for subject in SUBJECT_KEYWORDS:
        if subject in question_text:
            return subject
    return None


def _asks_unfinished(question_text: str) -> bool:
    return any(keyword in question_text for keyword in UNFINISHED_KEYWORDS)


def _no_match_answer(subject: str | None, asks_unfinished: bool) -> str:
    if subject:
        return f"今天没有{subject}作业哦，可以休息一下啦~"
    if asks_unfinished:
        return "太棒啦，今天的作业都写完啦，等爸爸妈妈确认就好~"
    return EMPTY_HOMEWORK_ANSWER


# --------------------------------------------------------------------------- #
# 真实可配置模式：OpenAI 兼容 HTTP 调用
# --------------------------------------------------------------------------- #
class _ConfiguredVoiceProvider:
    """共享 `Settings` 读取与配置校验（不出现任何硬编码地址/密钥）。

    - 问答（`/chat/completions`）与视觉解析同属文本/多模态大模型，使用主
      `AI_BASE_URL` / `AI_API_KEY`；
    - 语音识别与语音合成（`/audio/*`）使用 `effective_voice_*`：优先
      `AI_VOICE_BASE_URL` / `AI_VOICE_API_KEY`，留空自动回退主配置。
    """

    def __init__(self, settings: Settings) -> None:
        self._api_key = (settings.ai_api_key or "").strip()
        self._base_url = (settings.ai_base_url or "").strip().rstrip("/")
        self._voice_api_key = (settings.effective_voice_api_key or "").strip()
        self._voice_base_url = (
            (settings.effective_voice_base_url or "").strip().rstrip("/")
        )
        self._chat_model = (settings.ai_chat_model or "").strip()
        self._asr_model = (settings.ai_asr_model or "").strip()
        self._tts_model = (settings.ai_tts_model or "").strip()
        self._tts_voice = (settings.ai_tts_voice or "").strip()

    def _credentials(self, *, voice: bool) -> tuple[str, str]:
        if voice:
            return self._voice_base_url, self._voice_api_key
        return self._base_url, self._api_key

    def _ensure_config(self, *, model: str, voice: bool = False) -> None:
        base_url, api_key = self._credentials(voice=voice)
        if not api_key:
            raise VoiceServiceError(
                "未配置 AI_VOICE_API_KEY（或 AI_API_KEY），无法调用语音服务"
                if voice
                else "未配置 AI_API_KEY，无法调用语音服务"
            )
        if not base_url:
            raise VoiceServiceError(
                "未配置 AI_VOICE_BASE_URL（或 AI_BASE_URL），无法调用语音服务"
                if voice
                else "未配置 AI_BASE_URL，无法调用语音服务"
            )
        if not model:
            raise VoiceServiceError("未配置语音模型名称，无法调用语音服务")

    def _endpoint(self, path: str, *, voice: bool = False) -> str:
        base_url, _ = self._credentials(voice=voice)
        return f"{base_url}{path}"


class OpenAICompatibleSpeechRecognizer(
    _ConfiguredVoiceProvider, SpeechRecognizer
):
    """标准 `/audio/transcriptions` 转写调用。"""

    async def transcribe(
        self,
        audio: bytes,
        *,
        mime_type: str,
        filename: str,
        mock_transcript: str | None = None,
    ) -> str:
        del mock_transcript  # 真实 Provider 不使用测试注入口
        self._ensure_config(model=self._asr_model, voice=True)

        try:
            async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS) as client:
                response = await client.post(
                    self._endpoint("/audio/transcriptions", voice=True),
                    headers={"Authorization": f"Bearer {self._voice_api_key}"},
                    data={"model": self._asr_model},
                    files={
                        "file": (
                            filename or "recording.wav",
                            audio,
                            mime_type or "application/octet-stream",
                        )
                    },
                )
        except httpx.TimeoutException as exc:
            raise VoiceServiceError("语音识别服务响应超时，请稍后重试") from exc
        except httpx.HTTPError as exc:
            raise VoiceServiceError("语音识别服务连接失败，请稍后重试") from exc

        if response.status_code >= 400:
            raise VoiceServiceError("语音识别服务暂时不可用")
        try:
            body = response.json()
        except ValueError as exc:
            raise VoiceServiceError("语音识别服务返回了非 JSON 响应") from exc

        text = body.get("text") if isinstance(body, dict) else None
        return str(text).strip() if text else ""


class OpenAICompatibleHomeworkVoiceQA(
    _ConfiguredVoiceProvider, HomeworkVoiceQA
):
    """`/chat/completions` 生成儿童友好口语回答与命中作业 ID。"""

    async def answer(
        self, question_text: str, homeworks: list[HomeworkBrief]
    ) -> VoiceQAAnswer:
        if not homeworks:
            return VoiceQAAnswer(EMPTY_HOMEWORK_ANSWER, [])
        self._ensure_config(model=self._chat_model)

        payload = {
            "model": self._chat_model,
            "messages": [
                {"role": "system", "content": _qa_system_prompt()},
                {
                    "role": "user",
                    "content": _qa_user_prompt(question_text, homeworks),
                },
            ],
            "temperature": 0.3,
        }
        try:
            async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS) as client:
                response = await client.post(
                    self._endpoint("/chat/completions"),
                    headers={
                        "Authorization": f"Bearer {self._api_key}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )
        except httpx.TimeoutException as exc:
            raise VoiceServiceError("语音问答服务响应超时，请稍后重试") from exc
        except httpx.HTTPError as exc:
            raise VoiceServiceError("语音问答服务连接失败，请稍后重试") from exc

        if response.status_code >= 400:
            raise VoiceServiceError("语音问答服务暂时不可用")
        try:
            body = response.json()
        except ValueError as exc:
            raise VoiceServiceError("语音问答服务返回了非 JSON 响应") from exc

        content = _extract_message_text(body)
        parsed = _load_json_object(content or "")
        answer_text = str(parsed.get("answer_text") or "").strip()
        if not answer_text:
            raise VoiceServiceError("语音问答服务未返回有效回答")

        valid_ids = {item.id for item in homeworks}
        matched_ids: list[int] = []
        raw_ids = parsed.get("matched_item_ids")
        if isinstance(raw_ids, list):
            for value in raw_ids:
                if isinstance(value, bool):
                    continue
                try:
                    candidate = int(value)
                except (TypeError, ValueError):
                    continue
                if candidate in valid_ids and candidate not in matched_ids:
                    matched_ids.append(candidate)
        return VoiceQAAnswer(answer_text, matched_ids[:MAX_MATCHED_ITEMS])


class OpenAICompatibleSpeechSynthesizer(
    _ConfiguredVoiceProvider, SpeechSynthesizer
):
    """标准 `/audio/speech` 合成调用，产物按 mp3 缓存。"""

    audio_format = "mp3"
    content_type = "audio/mpeg"

    async def synthesize(self, text: str) -> bytes:
        self._ensure_config(model=self._tts_model, voice=True)

        payload = {
            "model": self._tts_model,
            "voice": self._tts_voice,
            "input": text,
            "response_format": self.audio_format,
        }
        try:
            async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS) as client:
                response = await client.post(
                    self._endpoint("/audio/speech", voice=True),
                    headers={
                        "Authorization": f"Bearer {self._voice_api_key}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )
        except httpx.TimeoutException as exc:
            raise VoiceServiceError("云端语音响应超时，请稍后重试") from exc
        except httpx.HTTPError as exc:
            raise VoiceServiceError("云端语音连接失败，请稍后重试") from exc

        if response.status_code >= 400 or not response.content:
            raise VoiceServiceError("云端语音暂时不可用")
        return response.content


# --------------------------------------------------------------------------- #
# 提示词与 JSON 容错解析
# --------------------------------------------------------------------------- #
def _qa_system_prompt() -> str:
    return (
        "你是“小星仔”，一个陪伴小学低年级孩子整理作业的口语助手。"
        "请依据给定的作业列表，用温柔、简短、儿童友好的中文口语回答孩子的问题。"
        "严格只输出一个 JSON 对象，不要输出 Markdown 代码块或任何解释，结构为："
        '{"answer_text": "回答文本", "matched_item_ids": [命中的作业 id]}。'
        "只能使用给定列表中真实存在的作业 id；没有匹配项时 matched_item_ids 为空数组，"
        f"列表为空时 answer_text 固定为：{EMPTY_HOMEWORK_ANSWER}"
    )


def _qa_user_prompt(question_text: str, homeworks: list[HomeworkBrief]) -> str:
    catalog = [
        {
            "id": item.id,
            "subject": item.subject,
            "content": item.content,
            "status": item.status,
            "homework_type": item.homework_type,
            "due_date": item.due_date,
        }
        for item in homeworks
    ]
    return (
        f"孩子的提问：{question_text}\n"
        "当前有效作业列表（JSON）：\n"
        f"{json.dumps(catalog, ensure_ascii=False)}\n"
        "请只依据该列表回答，并把命中的作业 id 放进 matched_item_ids。"
    )


def _extract_message_text(body: Any) -> str | None:
    if not isinstance(body, dict):
        return None
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices:
        return None
    message = choices[0].get("message") if isinstance(choices[0], dict) else None
    if not isinstance(message, dict):
        return None
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        texts = [
            part.get("text", "")
            for part in content
            if isinstance(part, dict) and isinstance(part.get("text"), str)
        ]
        return "".join(texts).strip() or None
    return None


def _load_json_object(text: str) -> dict[str, Any]:
    """容错解析模型输出：剥离代码块、截取首个 JSON 对象。"""
    cleaned = (text or "").strip()
    if "```" in cleaned:
        blocks = _JSON_FENCE_PATTERN.findall(cleaned)
        if blocks:
            cleaned = blocks[0].strip()

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        cleaned = cleaned[start : end + 1]
    try:
        parsed = json.loads(cleaned)
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


# --------------------------------------------------------------------------- #
# 工厂
# --------------------------------------------------------------------------- #
@dataclass(frozen=True, slots=True)
class VoiceProviderSet:
    asr: SpeechRecognizer
    qa: HomeworkVoiceQA
    tts: SpeechSynthesizer


def build_voice_provider(settings: Settings) -> VoiceProviderSet:
    """按 `AI_PROVIDER` 装配 ASR / 问答 / TTS 三件套。"""
    provider = (settings.ai_provider or "mock").strip().lower()
    if provider == "mock":
        return VoiceProviderSet(
            asr=MockSpeechRecognizer(),
            qa=MockHomeworkVoiceQA(),
            tts=MockSpeechSynthesizer(),
        )
    if provider in {"dashscope", "openai_compatible"}:
        return VoiceProviderSet(
            asr=OpenAICompatibleSpeechRecognizer(settings),
            qa=OpenAICompatibleHomeworkVoiceQA(settings),
            tts=OpenAICompatibleSpeechSynthesizer(settings),
        )
    raise VoiceServiceError(f"不支持的 AI_PROVIDER 配置：{provider}")


__all__ = [
    "DEFAULT_MOCK_QUESTION",
    "MOCK_TTS_FAIL_KEYWORD",
    "MOCK_UNHEARD_KEYWORD",
    "MockHomeworkVoiceQA",
    "MockSpeechRecognizer",
    "MockSpeechSynthesizer",
    "OpenAICompatibleHomeworkVoiceQA",
    "OpenAICompatibleSpeechRecognizer",
    "OpenAICompatibleSpeechSynthesizer",
    "VoiceProviderSet",
    "build_mock_tone_wav",
    "build_voice_provider",
]
