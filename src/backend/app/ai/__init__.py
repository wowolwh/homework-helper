"""可插拔 AI 适配层：视觉解析 Provider 与统一工厂。"""

from app.ai.base import (
    ParsedHomeworkItem,
    VisionHomeworkParser,
    VisionParserError,
    VisionParserTimeoutError,
)
from app.ai.providers import (
    MOCK_EMPTY_KEYWORD,
    MOCK_FAIL_KEYWORD,
    MockVisionParser,
    OpenAICompatibleVisionParser,
    build_vision_parser,
)

__all__ = [
    "MOCK_EMPTY_KEYWORD",
    "MOCK_FAIL_KEYWORD",
    "MockVisionParser",
    "OpenAICompatibleVisionParser",
    "ParsedHomeworkItem",
    "VisionHomeworkParser",
    "VisionParserError",
    "VisionParserTimeoutError",
    "build_vision_parser",
]
