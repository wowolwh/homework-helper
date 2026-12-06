"""作业与投喂事务服务。

职责边界（docs/Spec/T1.2-parent-homework-api.md 3.3 / 3.4）：
- 作业 CRUD 的多表写操作在调用方事务内完成（路由使用 `session_scope` 提交/回滚）；
- 投喂解析：先落盘并写入 `pending` 批次，再调用视觉 Provider，最后按解析结果
  在同一事务内更新批次状态 + 批量插入作业与配图关联；
- 解析异常或写库异常时单独把批次标记为 `failed`，原图与媒体记录一律保留以便重试。
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.ai.base import ParsedHomeworkItem, VisionHomeworkParser, VisionParserError
from app.ai.providers import build_vision_parser, default_due_date
from app.config import Settings
from app.db import session_scope
from app.models.entities import (
    CHINA_TZ,
    HomeworkItem,
    HomeworkItemMedia,
    MediaFile,
    RawSubmission,
    now_iso,
)
from app.schemas.homework import HomeworkItemUpsert
from app.services import media_service

EMPTY_PARSE_MESSAGE = "未识别出明确的作业条目"
PARSE_FAILED_PREFIX = "作业解析失败："
PARSE_UNEXPECTED_MESSAGE = "解析服务异常，请稍后重试"
PARSE_DB_FAILED_MESSAGE = "解析结果保存失败，请稍后重试"
MAX_ERROR_MESSAGE_LENGTH = 500
MAX_SUBJECT_LENGTH = 50
MAX_CONTENT_LENGTH = 2000


# --------------------------------------------------------------------------- #
# 时间与序列化
# --------------------------------------------------------------------------- #
def today_date_str() -> str:
    """东八区“今天”，统一用于布置日期与默认查询日期。"""
    return datetime.now(CHINA_TZ).date().isoformat()


def serialize_submission(submission: RawSubmission) -> dict[str, Any]:
    return {
        "id": submission.id,
        "raw_text": submission.raw_text,
        "parse_status": submission.parse_status,
        "error_message": submission.error_message,
        "created_at": submission.created_at,
    }


def _item_media_map(
    session: Session, item_ids: list[int]
) -> dict[int, list[dict[str, Any]]]:
    """批量读取作业配图，避免逐条 N+1 查询。"""
    if not item_ids:
        return {}
    rows = session.execute(
        select(HomeworkItemMedia, MediaFile)
        .join(MediaFile, HomeworkItemMedia.media_file_id == MediaFile.id)
        .where(HomeworkItemMedia.homework_item_id.in_(item_ids))
        .order_by(
            HomeworkItemMedia.homework_item_id,
            HomeworkItemMedia.display_order,
            MediaFile.id,
        )
    ).all()

    mapping: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for link, media in rows:
        mapping[link.homework_item_id].append(
            media_service.serialize_item_media(media, link.display_order)
        )
    return mapping


def serialize_homework_item(session: Session, item: HomeworkItem) -> dict[str, Any]:
    media_map = _item_media_map(session, [item.id])
    return {
        "id": item.id,
        "submission_id": item.submission_id,
        "subject": item.subject,
        "content": item.content,
        "homework_type": item.homework_type,
        "assigned_date": item.assigned_date,
        "due_date": item.due_date,
        "status": item.status,
        "sort_order": item.sort_order,
        "kid_marked_at": item.kid_marked_at,
        "parent_confirmed_at": item.parent_confirmed_at,
        "created_at": item.created_at,
        "updated_at": item.updated_at,
        "media_files": media_map.get(item.id, []),
    }


def _serialize_items(
    session: Session, items: list[HomeworkItem]
) -> list[dict[str, Any]]:
    return [serialize_homework_item(session, item) for item in items]


# --------------------------------------------------------------------------- #
# 作业 CRUD
# --------------------------------------------------------------------------- #
def _load_ordered_media(session: Session, media_ids: list[int]) -> list[MediaFile]:
    """按调用方顺序校验并取回媒体记录，缺失 ID 直接 400。"""
    if not media_ids:
        return []
    rows = session.execute(
        select(MediaFile).where(MediaFile.id.in_(media_ids))
    ).scalars()
    found = {media.id: media for media in rows}
    missing = [media_id for media_id in media_ids if media_id not in found]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"配图不存在：{sorted(set(missing))}",
        )
    return [found[media_id] for media_id in media_ids]


def _ensure_date_order(assigned_date: str, due_date: str) -> None:
    if due_date < assigned_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="截止日期不能早于布置日期",
        )


def _next_sort_order(session: Session, assigned_date: str) -> int:
    current_max = session.execute(
        select(func.max(HomeworkItem.sort_order)).where(
            HomeworkItem.assigned_date == assigned_date
        )
    ).scalar_one_or_none()
    return 0 if current_max is None else int(current_max) + 1


def _add_media_links(
    session: Session, item_id: int, media_rows: list[MediaFile]
) -> None:
    for order, media in enumerate(media_rows):
        session.add(
            HomeworkItemMedia(
                homework_item_id=item_id,
                media_file_id=media.id,
                display_order=order,
            )
        )


def list_homeworks(session: Session, target_date: str) -> dict[str, Any]:
    """查询指定日期作业：当日作业 + 仍有效的跨天周作业。"""
    stmt = (
        select(HomeworkItem)
        .where(
            or_(
                HomeworkItem.assigned_date == target_date,
                (
                    (HomeworkItem.homework_type == "weekly")
                    & (HomeworkItem.due_date >= target_date)
                    & (HomeworkItem.status != "completed")
                ),
            )
        )
        .order_by(
            HomeworkItem.assigned_date,
            HomeworkItem.sort_order,
            HomeworkItem.id,
        )
    )
    items = list(session.execute(stmt).scalars())
    return {"date": target_date, "items": _serialize_items(session, items)}


def create_homework_item(
    session: Session, payload: HomeworkItemUpsert
) -> dict[str, Any]:
    """新建作业 + 配图关联（同一事务，由调用方提交）。"""
    assigned_date = payload.assigned_date or today_date_str()
    due_date = payload.due_date or assigned_date
    _ensure_date_order(assigned_date, due_date)

    media_rows = _load_ordered_media(session, payload.media_file_ids or [])
    timestamp = now_iso()
    item = HomeworkItem(
        submission_id=None,
        subject=payload.subject,
        content=payload.content,
        homework_type=payload.homework_type,
        assigned_date=assigned_date,
        due_date=due_date,
        status="pending",
        sort_order=_next_sort_order(session, assigned_date),
        created_at=timestamp,
        updated_at=timestamp,
    )
    session.add(item)
    session.flush()
    _add_media_links(session, item.id, media_rows)
    session.flush()
    return serialize_homework_item(session, item)


def update_homework_item(
    session: Session, item_id: int, payload: HomeworkItemUpsert
) -> dict[str, Any]:
    """编辑作业主表并按 `media_file_ids` 重建配图关联（同一事务）。"""
    item = session.get(HomeworkItem, item_id)
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="作业不存在"
        )

    assigned_date = payload.assigned_date or item.assigned_date
    due_date = payload.due_date or item.due_date
    _ensure_date_order(assigned_date, due_date)

    item.subject = payload.subject
    item.content = payload.content
    item.homework_type = payload.homework_type
    item.assigned_date = assigned_date
    item.due_date = due_date
    item.updated_at = now_iso()

    if payload.media_file_ids is not None:
        media_rows = _load_ordered_media(session, payload.media_file_ids)
        for link in session.execute(
            select(HomeworkItemMedia).where(
                HomeworkItemMedia.homework_item_id == item_id
            )
        ).scalars():
            session.delete(link)
        session.flush()
        _add_media_links(session, item_id, media_rows)

    session.flush()
    return serialize_homework_item(session, item)


def delete_homework_item(session: Session, item_id: int) -> dict[str, Any]:
    """删除单条作业；关联表依赖外键 ON DELETE CASCADE 原子清理。"""
    item = session.get(HomeworkItem, item_id)
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="作业不存在"
        )
    session.delete(item)
    session.flush()
    return {"deleted": True, "id": item_id}


# --------------------------------------------------------------------------- #
# 投喂：pending 入库 → 解析 → 事务落库 / 失败降级
# --------------------------------------------------------------------------- #
def create_pending_submission(
    settings: Settings,
    raw_text: str | None,
    images: list[media_service.IncomingImage],
) -> int:
    """先落盘图片并写入 `pending` 批次，返回批次 ID（图片与批次同事务提交）。"""
    with session_scope() as session:
        submission = RawSubmission(
            raw_text=raw_text,
            parse_status="pending",
            error_message=None,
            created_at=now_iso(),
        )
        session.add(submission)
        session.flush()
        media_service.persist_images(
            settings, session, images, submission_id=submission.id
        )
        return int(submission.id)


def _submission_media(session: Session, submission_id: int) -> list[MediaFile]:
    return list(
        session.execute(
            select(MediaFile)
            .where(MediaFile.submission_id == submission_id)
            .order_by(MediaFile.id)
        ).scalars()
    )


def _load_image_paths(
    settings: Settings, media_rows: list[MediaFile]
) -> tuple[list[Path], dict[int, int]]:
    """收集仍可读取的原图路径，并返回“原下标 → 有效下标”映射。"""
    paths: list[Path] = []
    mapping: dict[int, int] = {}
    for index, media in enumerate(media_rows):
        try:
            path = media_service.storage_path_to_file(settings, media.storage_path)
        except media_service.MediaValidationError:
            continue
        if not path.is_file():
            continue
        mapping[index] = len(paths)
        paths.append(path)
    return paths, mapping


def _sanitize_parsed_item(
    entry: Any, today_iso: str, index_map: dict[int, int]
) -> dict[str, Any] | None:
    """入库前最后一道防线：补齐/夹紧字段，丢弃无内容条目。"""
    if not isinstance(entry, dict):
        return None

    content = str(entry.get("content") or "").strip()
    if not content:
        return None

    subject = str(entry.get("subject") or "").strip() or "其他"
    homework_type = "weekly" if entry.get("homework_type") == "weekly" else "daily"

    due_date = str(entry.get("due_date") or "").strip()
    try:
        parsed_due = date.fromisoformat(due_date)
    except ValueError:
        parsed_due = None
    if parsed_due is None or parsed_due < date.fromisoformat(today_iso):
        due_date = default_due_date(homework_type, today_iso)

    raw_indices = entry.get("image_indices") or []
    indices: list[int] = []
    if isinstance(raw_indices, list):
        for value in raw_indices:
            if isinstance(value, bool) or not isinstance(value, int):
                continue
            mapped = index_map.get(value)
            if mapped is not None:
                indices.append(mapped)

    return {
        "subject": subject[:MAX_SUBJECT_LENGTH],
        "content": content[:MAX_CONTENT_LENGTH],
        "homework_type": homework_type,
        "due_date": due_date,
        "image_indices": list(dict.fromkeys(indices)),
    }


def _build_submission_result(
    session: Session, submission: RawSubmission, media_rows: list[MediaFile]
) -> dict[str, Any]:
    items = list(
        session.execute(
            select(HomeworkItem)
            .where(HomeworkItem.submission_id == submission.id)
            .order_by(HomeworkItem.id)
        ).scalars()
    )
    return {
        "submission": serialize_submission(submission),
        "media_files": [media_service.serialize_media(m) for m in media_rows],
        "homework_items": _serialize_items(session, items),
    }


def _apply_parse_result(
    submission_id: int,
    parsed_items: list[ParsedHomeworkItem],
    index_map: dict[int, int],
) -> dict[str, Any]:
    """同一事务内：清理旧解析结果 + 更新批次状态 + 插入作业与配图关联。"""
    today_iso = today_date_str()
    sanitized = [
        item
        for item in (
            _sanitize_parsed_item(entry, today_iso, index_map)
            for entry in parsed_items
        )
        if item is not None
    ]

    with session_scope() as session:
        submission = session.get(RawSubmission, submission_id)
        if submission is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="投喂记录不存在"
            )
        media_rows = _submission_media(session, submission_id)

        # 重试幂等：先清空该批次上一次的解析结果（关联表随外键级联清理）
        for old_id in list(
            session.execute(
                select(HomeworkItem.id).where(
                    HomeworkItem.submission_id == submission_id
                )
            ).scalars()
        ):
            old_item = session.get(HomeworkItem, old_id)
            if old_item is not None:
                session.delete(old_item)
        session.flush()

        if not sanitized:
            submission.parse_status = "empty"
            submission.error_message = EMPTY_PARSE_MESSAGE
            session.flush()
            return _build_submission_result(session, submission, media_rows)

        for order, entry in enumerate(sanitized):
            item = HomeworkItem(
                submission_id=submission_id,
                subject=entry["subject"],
                content=entry["content"],
                homework_type=entry["homework_type"],
                assigned_date=today_iso,
                due_date=entry["due_date"],
                status="pending",
                sort_order=order,
                created_at=now_iso(),
                updated_at=now_iso(),
            )
            session.add(item)
            session.flush()
            for display_order, media_index in enumerate(entry["image_indices"]):
                if 0 <= media_index < len(media_rows):
                    session.add(
                        HomeworkItemMedia(
                            homework_item_id=item.id,
                            media_file_id=media_rows[media_index].id,
                            display_order=display_order,
                        )
                    )
            session.flush()

        submission.parse_status = "parsed"
        submission.error_message = None
        session.flush()
        return _build_submission_result(session, submission, media_rows)


def _mark_submission_failed(submission_id: int, reason: str) -> dict[str, Any]:
    """解析/写库失败兜底：只改批次状态，保留原图与媒体记录供重试。"""
    message = f"{PARSE_FAILED_PREFIX}{reason}"[:MAX_ERROR_MESSAGE_LENGTH]
    with session_scope() as session:
        submission = session.get(RawSubmission, submission_id)
        if submission is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="投喂记录不存在"
            )
        submission.parse_status = "failed"
        submission.error_message = message
        session.flush()
        media_rows = _submission_media(session, submission_id)
        return _build_submission_result(session, submission, media_rows)


async def parse_and_apply(
    settings: Settings,
    submission_id: int,
    *,
    parser: VisionHomeworkParser | None = None,
    is_retry: bool = False,
) -> dict[str, Any]:
    """对指定批次执行一次完整解析并落库，任何失败都降级为 `failed` 响应。"""
    active_parser: VisionHomeworkParser | None = None
    try:
        try:
            active_parser = parser or build_vision_parser(settings)
        except VisionParserError as exc:
            return _mark_submission_failed(submission_id, str(exc))

        with session_scope() as session:
            submission = session.get(RawSubmission, submission_id)
            if submission is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="投喂记录不存在",
                )
            raw_text = submission.raw_text
            media_rows = _submission_media(session, submission_id)

        image_paths, index_map = _load_image_paths(settings, media_rows)

        try:
            parsed_items = await active_parser.parse(
                raw_text, image_paths, today_date_str(), is_retry=is_retry
            )
        except VisionParserError as exc:
            return _mark_submission_failed(submission_id, str(exc))
        except Exception:  # pragma: no cover - Provider 内部的未知异常
            return _mark_submission_failed(submission_id, PARSE_UNEXPECTED_MESSAGE)

        try:
            return _apply_parse_result(submission_id, parsed_items, index_map)
        except HTTPException:
            raise
        except (SQLAlchemyError, ValueError, TypeError):
            return _mark_submission_failed(submission_id, PARSE_DB_FAILED_MESSAGE)
    finally:
        if active_parser is not None:
            await active_parser.aclose()


async def retry_submission(
    settings: Settings,
    submission_id: int,
    *,
    raw_text_override: str | None = None,
    parser: VisionHomeworkParser | None = None,
) -> dict[str, Any]:
    """按批次重试解析；允许用新文本覆盖原文本（例如家长修正了作业内容）。"""
    with session_scope() as session:
        submission = session.get(RawSubmission, submission_id)
        if submission is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="投喂记录不存在"
            )
        if raw_text_override is not None:
            cleaned = raw_text_override.strip()
            submission.raw_text = cleaned or None
    return await parse_and_apply(
        settings, submission_id, parser=parser, is_retry=True
    )


__all__ = [
    "EMPTY_PARSE_MESSAGE",
    "create_homework_item",
    "create_pending_submission",
    "delete_homework_item",
    "list_homeworks",
    "parse_and_apply",
    "retry_submission",
    "serialize_homework_item",
    "serialize_submission",
    "today_date_str",
    "update_homework_item",
]
