"""ASR / 语音问答 / TTS 抽象基类与跨层公共契约。

语音 Provider 只做无状态推理，不读写数据库；作业查询与缓存编排由
`app.services.voice_service` 统一负责（docs/Spec/T3.1-voice-and-tts-api.md 3.2）。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

#: 当日无有效作业时的统一友好空状态提示（mock 与真实 Provider 共用兜底文案）
EMPTY_HOMEWORK_ANSWER = (
    "爸爸妈妈还没上传今天的作业哦，可以先休息一会儿，等下再来看看吧~"
)

#: 未听清 / ASR 降级时的统一温和提示
UNRECOGNIZED_ANSWER = "小星仔没听清哦，请靠近平板再说一遍吧~"


class VoiceServiceError(RuntimeError):
    """语音服务失败（缺 Key、超时、HTTP 异常、合成失败等）。

    由上层编排捕获后做降级：TTS 失败返回 503 + fallback_text，
    ASR 失败按“未听清”处理，不向前端暴露底层堆栈。
    """


@dataclass(frozen=True, slots=True)
class HomeworkBrief:
    """语音问答所需的作业只读视图（与 ORM 解耦，便于单独测试）。"""

    id: int
    subject: str
    content: str
    status: str
    homework_type: str
    due_date: str


@dataclass(frozen=True, slots=True)
class VoiceQAAnswer:
    """语音问答结果：儿童友好口语回答 + 命中的作业 ID。"""

    answer_text: str
    matched_item_ids: list[int] = field(default_factory=list)


class SpeechRecognizer(ABC):
    """语音识别（ASR）：音频字节 → 文本。"""

    @abstractmethod
    async def transcribe(
        self,
        audio: bytes,
        *,
        mime_type: str,
        filename: str,
        mock_transcript: str | None = None,
    ) -> str:
        """返回识别文本；`mock_transcript` 仅 mock Provider 使用。"""


class HomeworkVoiceQA(ABC):
    """口语问答：问题文本 + 实时作业列表 → 回答与命中作业 ID。"""

    @abstractmethod
    async def answer(
        self, question_text: str, homeworks: list[HomeworkBrief]
    ) -> VoiceQAAnswer:
        """生成儿童友好的口语回答。"""


class SpeechSynthesizer(ABC):
    """语音合成（TTS）：文本 → 音频字节。"""

    #: 落盘扩展名（`mp3` / `wav`）
    audio_format: str = "wav"
    #: 音频 MIME 类型
    content_type: str = "audio/wav"

    @abstractmethod
    async def synthesize(self, text: str) -> bytes:
        """合成音频；失败时抛 `VoiceServiceError`。"""


__all__ = [
    "EMPTY_HOMEWORK_ANSWER",
    "HomeworkBrief",
    "HomeworkVoiceQA",
    "SpeechRecognizer",
    "SpeechSynthesizer",
    "UNRECOGNIZED_ANSWER",
    "VoiceQAAnswer",
    "VoiceServiceError",
]
