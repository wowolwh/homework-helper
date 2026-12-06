"""可插拔多模态视觉解析适配层的抽象契约。

设计约束（docs/Spec/T1.2-parent-homework-api.md 3.2）：
- 输入固定为 `(raw_text, image_paths, today_date)`，输出结构化作业列表；
- 模型名、服务地址与 API Key 一律从 `Settings` 读取，禁止硬编码；
- Provider 只做无状态推理，不写数据库，事务由 `app.services.homework_service` 统一编排。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import TypedDict


class ParsedHomeworkItem(TypedDict):
    """单条结构化作业（解析层与入库层之间的稳定契约）。"""

    subject: str
    content: str
    homework_type: str  # "daily" | "weekly"
    due_date: str  # YYYY-MM-DD
    image_indices: list[int]  # 关联本次投喂图片在 image_paths 中的下标


class VisionParserError(RuntimeError):
    """视觉解析失败（网络异常、鉴权失败、服务端报错等）。

    由投喂服务捕获后落库为 `raw_submissions.parse_status = 'failed'`，
    不向家长暴露底层堆栈。
    """


class VisionParserTimeoutError(VisionParserError):
    """视觉解析超时（或 mock 模式下的超时兜底关键词）。"""


class VisionHomeworkParser(ABC):
    """多模态视觉解析适配器基类。"""

    #: Provider 标识，便于日志与自检断言
    name: str = "base"

    @abstractmethod
    async def parse(
        self,
        raw_text: str | None,
        image_paths: list[Path],
        today_date: str,
        *,
        is_retry: bool = False,
    ) -> list[ParsedHomeworkItem]:
        """解析微信群文本与图片，返回结构化作业列表（可能为空列表）。

        `is_retry=True` 表示这是对同一失败批次的重新解析（家长点“重试”），
        Provider 可借此区分首次调用与重试（例如 mock 把超时模拟为一次性故障）。
        """

    async def aclose(self) -> None:
        """释放 Provider 持有的资源（如底层 HTTP 连接池）。"""
        return None


__all__ = [
    "ParsedHomeworkItem",
    "VisionHomeworkParser",
    "VisionParserError",
    "VisionParserTimeoutError",
]
