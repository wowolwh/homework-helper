"""上传音频校验与 16kHz 单声道 WAV 标准化转码封装。

设计约束（docs/Spec/T3.1-voice-and-tts-api.md 3.1）：
- 单文件上限 10MB，空文件拒绝；
- 运行时用 `shutil.which("ffmpeg")` 探测转码能力：存在则统一转为
  `16kHz / 单声道 / 16-bit PCM WAV`（15 秒超时保护，临时文件自动清理）；
- 本机未安装 ffmpeg 时安全透传原始字节并标记 `converted=False`，
  保证 `AI_PROVIDER=mock` 的无 Key 开发与自动化验收不依赖外部二进制。
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

MAX_AUDIO_BYTES = 10 * 1024 * 1024  # 单文件 10MB
FFMPEG_TIMEOUT_SECONDS = 15
TARGET_SAMPLE_RATE = 16000
TARGET_CHANNELS = 1
TARGET_SAMPLE_WIDTH = 2  # 16-bit PCM
TARGET_SAMPLE_FORMAT = "s16"
DEFAULT_AUDIO_MIME = "application/octet-stream"

#: 常见浏览器录音容器后缀（仅用于给 ffmpeg 提供输入格式提示）
_ALLOWED_SUFFIXES = frozenset(
    {".webm", ".mp4", ".m4a", ".ogg", ".oga", ".opus", ".wav", ".mp3", ".aac", ".flac"}
)
_MIME_BY_SUFFIX: dict[str, str] = {
    ".webm": "audio/webm",
    ".mp4": "audio/mp4",
    ".m4a": "audio/mp4",
    ".ogg": "audio/ogg",
    ".oga": "audio/ogg",
    ".opus": "audio/opus",
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".aac": "audio/aac",
    ".flac": "audio/flac",
}


class AudioValidationError(ValueError):
    """音频上传校验失败（空文件 / 超限），由路由转 400。"""


@dataclass(frozen=True, slots=True)
class NormalizedAudio:
    """标准化结果：`converted=False` 表示本机无 ffmpeg，原始字节透传。"""

    data: bytes
    mime_type: str
    filename: str
    converted: bool


def is_ffmpeg_available() -> bool:
    """运行时探测本机是否具备 ffmpeg 可执行文件。"""
    return shutil.which("ffmpeg") is not None


def validate_audio(data: bytes, filename: str | None = None) -> None:
    """校验非空与大小上限；不解析音频内容本身。"""
    if not data:
        raise AudioValidationError("录音文件为空，请重新录制")
    if len(data) > MAX_AUDIO_BYTES:
        limit_mb = MAX_AUDIO_BYTES // (1024 * 1024)
        raise AudioValidationError(f"录音文件不能超过 {limit_mb}MB")


def _safe_filename(filename: str | None) -> str:
    """只保留文件名本身，剔除客户端携带的路径。"""
    raw = (filename or "").strip().replace("\\", "/")
    name = Path(raw).name.strip()
    return name or "recording"


def _suffix_for(filename: str, mime_type: str) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix in _ALLOWED_SUFFIXES:
        return suffix
    for candidate, candidate_mime in _MIME_BY_SUFFIX.items():
        if candidate_mime == mime_type:
            return candidate
    return ".webm"


def _guess_mime_type(filename: str, content_type: str | None) -> str:
    declared = (content_type or "").split(";")[0].strip().lower()
    if declared.startswith("audio/"):
        return declared
    if declared == "video/webm":  # 部分浏览器 MediaRecorder 的政策性声明
        return "audio/webm"
    if declared not in {"", "application/octet-stream", "binary/octet-stream"}:
        return declared
    return _MIME_BY_SUFFIX.get(Path(filename).suffix.lower(), DEFAULT_AUDIO_MIME)


def _convert_with_ffmpeg(data: bytes, filename: str, mime_type: str) -> bytes | None:
    """调用 ffmpeg 转 16kHz 单声道 WAV；失败或超时返回 `None` 交由上层透传。"""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return None

    suffix = _suffix_for(filename, mime_type)
    with tempfile.TemporaryDirectory(prefix="hh-audio-") as temp_dir:
        source = Path(temp_dir) / f"input{suffix}"
        target = Path(temp_dir) / "output.wav"
        source.write_bytes(data)

        command = [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-nostdin",
            "-y",
            "-i",
            str(source),
            "-ac",
            str(TARGET_CHANNELS),
            "-ar",
            str(TARGET_SAMPLE_RATE),
            "-sample_fmt",
            TARGET_SAMPLE_FORMAT,
            "-c:a",
            "pcm_s16le",
            str(target),
        ]
        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                timeout=FFMPEG_TIMEOUT_SECONDS,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None

        # WAV 头至少 44 字节，过小视为转换失败
        if completed.returncode != 0 or not target.is_file():
            return None
        if target.stat().st_size <= 44:
            return None
        return target.read_bytes()


def normalize_audio(
    data: bytes,
    *,
    filename: str | None = None,
    content_type: str | None = None,
) -> NormalizedAudio:
    """校验音频并按需转码为 16kHz 单声道 WAV。

    - 无 ffmpeg：原样透传（`converted=False`）；
    - 有 ffmpeg 但转码失败/超时：同样透传原始字节，避免阻断语音链路。
    """
    validate_audio(data, filename)

    safe_name = _safe_filename(filename)
    mime_type = _guess_mime_type(safe_name, content_type)

    if not is_ffmpeg_available():
        return NormalizedAudio(
            data=data,
            mime_type=mime_type,
            filename=safe_name,
            converted=False,
        )

    converted = _convert_with_ffmpeg(data, safe_name, mime_type)
    if converted is None:
        return NormalizedAudio(
            data=data,
            mime_type=mime_type,
            filename=safe_name,
            converted=False,
        )

    return NormalizedAudio(
        data=converted,
        mime_type="audio/wav",
        filename=f"{Path(safe_name).stem or 'recording'}.wav",
        converted=True,
    )


__all__ = [
    "AudioValidationError",
    "FFMPEG_TIMEOUT_SECONDS",
    "MAX_AUDIO_BYTES",
    "NormalizedAudio",
    "TARGET_CHANNELS",
    "TARGET_SAMPLE_RATE",
    "TARGET_SAMPLE_WIDTH",
    "is_ffmpeg_available",
    "normalize_audio",
    "validate_audio",
]
