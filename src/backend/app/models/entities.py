"""SQLAlchemy 2.0 ORM 实体定义。

严格对照 docs/facts/database-schema.md：
- 4 张表：raw_submissions / media_files / homework_items / homework_item_media
- 全部字段、默认值、CHECK 约束、外键级联规则与 5 个索引。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

# 项目约定：时间戳统一为带东八区偏移的 ISO-8601 字符串
CHINA_TZ = timezone(timedelta(hours=8))


def now_iso() -> str:
    """返回东八区当前时间戳，例如 2026-12-06T17:30:00+08:00。"""
    return datetime.now(CHINA_TZ).isoformat(timespec="seconds")


class RawSubmission(Base):
    """原始投喂批次表。"""

    __tablename__ = "raw_submissions"
    __table_args__ = (
        CheckConstraint(
            "parse_status IN ('pending', 'parsed', 'empty', 'failed')",
            name="ck_raw_submissions_parse_status",
        ),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    raw_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    parse_status: Mapped[str] = mapped_column(
        Text, nullable=False, default="pending", server_default=text("'pending'")
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=now_iso)


class MediaFile(Base):
    """上传媒体文件元数据表（原图物理文件落盘于 DATA_DIR/uploads/images/）。"""

    __tablename__ = "media_files"
    __table_args__ = (
        CheckConstraint("file_size > 0", name="ck_media_files_file_size_positive"),
        Index("idx_media_submission", "submission_id"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    submission_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey(
            "raw_submissions.id",
            ondelete="SET NULL",
            onupdate="CASCADE",
            name="fk_media_files_submission_id",
        ),
        nullable=True,
    )
    original_name: Mapped[str] = mapped_column(Text, nullable=False)
    storage_path: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    mime_type: Mapped[str] = mapped_column(Text, nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=now_iso)


class HomeworkItem(Base):
    """结构化作业条目主表（孩子打卡 → 家长二次确认四态流转）。"""

    __tablename__ = "homework_items"
    __table_args__ = (
        CheckConstraint(
            "length(trim(subject)) > 0", name="ck_homework_items_subject_not_blank"
        ),
        CheckConstraint(
            "length(trim(content)) > 0", name="ck_homework_items_content_not_blank"
        ),
        CheckConstraint(
            "homework_type IN ('daily', 'weekly')",
            name="ck_homework_items_homework_type",
        ),
        CheckConstraint(
            "due_date >= assigned_date", name="ck_homework_items_due_date_order"
        ),
        CheckConstraint(
            "status IN ('pending', 'waiting_confirm', 'completed', 'rework')",
            name="ck_homework_items_status",
        ),
        Index("idx_homework_assigned_status", "assigned_date", "status"),
        Index("idx_homework_weekly_due", "homework_type", "due_date", "status"),
        Index("idx_homework_status_assigned", "status", "assigned_date"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    submission_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey(
            "raw_submissions.id",
            ondelete="SET NULL",
            onupdate="CASCADE",
            name="fk_homework_items_submission_id",
        ),
        nullable=True,
    )
    subject: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    homework_type: Mapped[str] = mapped_column(
        Text, nullable=False, default="daily", server_default=text("'daily'")
    )
    assigned_date: Mapped[str] = mapped_column(Text, nullable=False)
    due_date: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="pending", server_default=text("'pending'")
    )
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    kid_marked_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    parent_confirmed_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=now_iso)
    updated_at: Mapped[str] = mapped_column(
        Text, nullable=False, default=now_iso, onupdate=now_iso
    )


class HomeworkItemMedia(Base):
    """作业条目与上传图片的多对多关联表。"""

    __tablename__ = "homework_item_media"
    __table_args__ = (
        Index("idx_item_media_file", "media_file_id"),
        {"sqlite_autoincrement": False},
    )

    homework_item_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey(
            "homework_items.id",
            ondelete="CASCADE",
            onupdate="CASCADE",
            name="fk_homework_item_media_homework_item_id",
        ),
        primary_key=True,
    )
    media_file_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey(
            "media_files.id",
            ondelete="CASCADE",
            onupdate="CASCADE",
            name="fk_homework_item_media_media_file_id",
        ),
        primary_key=True,
    )
    display_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )


__all__ = ["HomeworkItem", "HomeworkItemMedia", "MediaFile", "RawSubmission"]
