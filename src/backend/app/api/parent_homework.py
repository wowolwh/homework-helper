"""家长端图文投喂、失败重试、作业条目 CRUD 与二次确认接口。"""

from __future__ import annotations

from datetime import date as date_type

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)

from app.auth.security import get_request_settings, require_parent
from app.db import session_scope
from app.schemas.homework import (
    DeleteHomeworkOut,
    HomeworkItemOut,
    HomeworkItemUpsert,
    HomeworkListOut,
    PendingHistoryOut,
    SubmissionResultOut,
)
from app.services import homework_service, media_service

router = APIRouter(prefix="/api/parent", tags=["parent-homework"])


def _parse_query_date(value: str | None) -> str:
    """校验查询日期；缺省为东八区今日。"""
    if value is None:
        return homework_service.today_date_str()
    try:
        parsed = date_type.fromisoformat(value)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="日期格式必须为 YYYY-MM-DD",
        ) from exc
    if parsed.isoformat() != value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="日期格式必须为 YYYY-MM-DD",
        )
    return value


def _to_incoming_images(
    uploads: list[UploadFile], contents: list[bytes]
) -> list[media_service.IncomingImage]:
    return [
        media_service.IncomingImage(
            data=data,
            filename=upload.filename or "",
            content_type=upload.content_type,
        )
        for upload, data in zip(uploads, contents, strict=True)
    ]


async def _read_uploads(uploads: list[UploadFile]) -> list[bytes]:
    return [await upload.read() for upload in uploads]


# --------------------------------------------------------------------------- #
# 图文投喂与重试（FN-001）
# --------------------------------------------------------------------------- #
@router.post(
    "/submissions",
    response_model=SubmissionResultOut,
    summary="提交微信群图文作业并触发视觉解析",
)
async def create_submission(
    request: Request,
    raw_text: str | None = Form(default=None),
    files: list[UploadFile] | None = File(default=None),
    _role: str = Depends(require_parent),
) -> SubmissionResultOut:
    settings = get_request_settings(request)
    uploads = files or []
    text = (raw_text or "").strip() or None
    if text is None and not uploads:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="请至少输入文字或上传一张图片",
        )

    images = _to_incoming_images(uploads, await _read_uploads(uploads))
    try:
        submission_id = homework_service.create_pending_submission(
            settings, text, images
        )
    except media_service.MediaValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc

    payload = await homework_service.parse_and_apply(settings, submission_id)
    return SubmissionResultOut.model_validate(payload)


@router.post(
    "/submissions/{submission_id}/retry",
    response_model=SubmissionResultOut,
    summary="按批次重试解析（可用新文本覆盖原文）",
)
async def retry_submission(
    submission_id: int,
    request: Request,
    raw_text: str | None = Form(default=None),
    _role: str = Depends(require_parent),
) -> SubmissionResultOut:
    settings = get_request_settings(request)
    payload = await homework_service.retry_submission(
        settings, submission_id, raw_text_override=raw_text
    )
    return SubmissionResultOut.model_validate(payload)


# --------------------------------------------------------------------------- #
# 作业条目 CRUD（FN-002）
# --------------------------------------------------------------------------- #
@router.get(
    "/homeworks",
    response_model=HomeworkListOut,
    summary="按日期查询当日作业与有效周作业",
)
def list_homeworks(
    request: Request,
    date: str | None = Query(default=None, description="YYYY-MM-DD，默认东八区今日"),
    _role: str = Depends(require_parent),
) -> HomeworkListOut:
    del request  # 查询条件全部来自 Query 参数
    target_date = _parse_query_date(date)
    with session_scope() as session:
        payload = homework_service.list_homeworks(session, target_date)
    return HomeworkListOut.model_validate(payload)


@router.get(
    "/homeworks/pending-history",
    response_model=PendingHistoryOut,
    summary="近期未结历史日作业提醒（waiting_confirm 置顶）",
)
def list_pending_history(
    days: int = Query(
        default=homework_service.PENDING_HISTORY_DEFAULT_DAYS,
        ge=homework_service.PENDING_HISTORY_MIN_DAYS,
        le=homework_service.PENDING_HISTORY_MAX_DAYS,
        description="回溯天数，取值 1..30",
    ),
    _role: str = Depends(require_parent),
) -> PendingHistoryOut:
    with session_scope() as session:
        payload = homework_service.list_pending_history(session, days)
    return PendingHistoryOut.model_validate(payload)


@router.post(
    "/homeworks",
    response_model=HomeworkItemOut,
    status_code=status.HTTP_201_CREATED,
    summary="手动新建单条作业（可绑定已上传图片）",
)
def create_homework(
    payload: HomeworkItemUpsert,
    _role: str = Depends(require_parent),
) -> HomeworkItemOut:
    with session_scope() as session:
        created = homework_service.create_homework_item(session, payload)
    return HomeworkItemOut.model_validate(created)


@router.put(
    "/homeworks/{item_id}",
    response_model=HomeworkItemOut,
    summary="编辑作业（主表与配图关联同一事务重建）",
)
def update_homework(
    item_id: int,
    payload: HomeworkItemUpsert,
    _role: str = Depends(require_parent),
) -> HomeworkItemOut:
    with session_scope() as session:
        updated = homework_service.update_homework_item(session, item_id, payload)
    return HomeworkItemOut.model_validate(updated)


@router.delete(
    "/homeworks/{item_id}",
    response_model=DeleteHomeworkOut,
    summary="删除单条作业（关联表外键级联清理）",
)
def delete_homework(
    item_id: int,
    _role: str = Depends(require_parent),
) -> DeleteHomeworkOut:
    with session_scope() as session:
        result = homework_service.delete_homework_item(session, item_id)
    return DeleteHomeworkOut.model_validate(result)


# --------------------------------------------------------------------------- #
# 家长二次确认闭环（FN-003 / FN-007）
# --------------------------------------------------------------------------- #
@router.post(
    "/homeworks/{item_id}/confirm",
    response_model=HomeworkItemOut,
    summary="家长确认完成：任意状态 → completed",
)
def confirm_homework(
    item_id: int,
    _role: str = Depends(require_parent),
) -> HomeworkItemOut:
    with session_scope() as session:
        payload = homework_service.confirm_homework(session, item_id)
    return HomeworkItemOut.model_validate(payload)


@router.post(
    "/homeworks/{item_id}/rework",
    response_model=HomeworkItemOut,
    summary="家长退回重做：任意状态 → rework 并清空孩子打卡时间",
)
def rework_homework(
    item_id: int,
    _role: str = Depends(require_parent),
) -> HomeworkItemOut:
    with session_scope() as session:
        payload = homework_service.rework_homework(session, item_id)
    return HomeworkItemOut.model_validate(payload)


__all__ = ["router"]
