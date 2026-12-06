"""家长端投喂、媒体与作业 CRUD 的请求/响应模型。

契约来源：docs/Spec/T1.2-parent-homework-api.md 第 3 节。
- 媒体上传响应固定 5 个字段（`id / original_name / mime_type / file_size / url`）；
- 作业条目响应固定 14 个字段，`media_files` 额外带 `display_order`；
- 日期统一 `YYYY-MM-DD`，时间戳沿用带东八区偏移的 ISO-8601 字符串。
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

HomeworkType = Literal["daily", "weekly"]
HomeworkStatus = Literal["pending", "waiting_confirm", "completed", "rework"]
ParseStatus = Literal["pending", "parsed", "empty", "failed"]

MAX_SUBJECT_LENGTH = 50
MAX_CONTENT_LENGTH = 2000
MAX_MEDIA_FILE_IDS = 20


def _validate_iso_date(value: str) -> str:
    """校验 `YYYY-MM-DD` 且必须是真实存在的日历日期。"""
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:  # 格式或日历非法
        raise ValueError("日期格式必须为 YYYY-MM-DD") from exc
    if parsed.isoformat() != value:
        raise ValueError("日期格式必须为 YYYY-MM-DD")
    return value


class MediaFileOut(BaseModel):
    """媒体文件对外视图（上传接口与投喂响应使用）。"""

    id: int
    original_name: str
    mime_type: str
    file_size: int
    url: str


class HomeworkMediaOut(MediaFileOut):
    """作业条目内嵌的配图视图，额外携带多图展示顺序。"""

    display_order: int = 0


class MediaUploadResponse(BaseModel):
    items: list[MediaFileOut]


class RawSubmissionOut(BaseModel):
    id: int
    raw_text: str | None
    parse_status: ParseStatus
    error_message: str | None
    created_at: str


class HomeworkItemOut(BaseModel):
    """作业条目完整输出（SPEC 3.4 固定字段集合）。"""

    id: int
    submission_id: int | None
    subject: str
    content: str
    homework_type: HomeworkType
    assigned_date: str
    due_date: str
    status: HomeworkStatus
    sort_order: int
    kid_marked_at: str | None
    parent_confirmed_at: str | None
    created_at: str
    updated_at: str
    media_files: list[HomeworkMediaOut] = Field(default_factory=list)


class HomeworkListOut(BaseModel):
    date: str
    items: list[HomeworkItemOut]


class KidHomeworkSummary(BaseModel):
    """孩子端今日看板的四态统计。"""

    total: int
    pending: int
    rework: int
    waiting_confirm: int
    completed: int


class KidHomeworkListOut(BaseModel):
    """孩子端有效作业列表（含 30 秒静默轮询所需的增量锚点）。"""

    date: str
    latest_updated_at: str | None = None
    summary: KidHomeworkSummary
    items: list[HomeworkItemOut]


class PendingHistoryOut(BaseModel):
    """家长端近期未结历史日作业提醒。"""

    days: int
    items: list[HomeworkItemOut]


class SubmissionResultOut(BaseModel):
    """投喂 / 重试接口统一响应。"""

    submission: RawSubmissionOut
    media_files: list[MediaFileOut]
    homework_items: list[HomeworkItemOut]


class HomeworkItemUpsert(BaseModel):
    """作业新建 / 编辑入参（PUT 为整体覆盖语义，配图按 `media_file_ids` 重建）。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    subject: str = Field(min_length=1, max_length=MAX_SUBJECT_LENGTH)
    content: str = Field(min_length=1, max_length=MAX_CONTENT_LENGTH)
    homework_type: HomeworkType = "daily"
    assigned_date: str | None = None
    due_date: str | None = None
    # None 表示“不修改配图”（PUT 时保留原有配图）；[] 表示清空；有值时按顺序重建
    media_file_ids: list[int] | None = Field(
        default=None, max_length=MAX_MEDIA_FILE_IDS
    )

    @field_validator("subject", "content")
    @classmethod
    def _reject_blank_text(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("不能为空白内容")
        return stripped

    @field_validator("assigned_date", "due_date")
    @classmethod
    def _check_date_format(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_iso_date(value)

    @field_validator("media_file_ids")
    @classmethod
    def _normalize_media_ids(cls, value: list[int] | None) -> list[int] | None:
        if value is None:
            return None
        # 去重并保持调用方给出的顺序（决定配图 display_order）
        return list(dict.fromkeys(value))


class DeleteHomeworkOut(BaseModel):
    deleted: bool
    id: int


__all__ = [
    "DeleteHomeworkOut",
    "HomeworkItemOut",
    "HomeworkItemUpsert",
    "HomeworkListOut",
    "HomeworkMediaOut",
    "HomeworkStatus",
    "HomeworkType",
    "KidHomeworkListOut",
    "KidHomeworkSummary",
    "MediaFileOut",
    "MediaUploadResponse",
    "ParseStatus",
    "PendingHistoryOut",
    "RawSubmissionOut",
    "SubmissionResultOut",
]
