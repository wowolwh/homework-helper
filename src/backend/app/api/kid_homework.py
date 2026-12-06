"""孩子端作业看板与打卡/撤回接口（FN-004 / FN-007）。

鉴权口径：本模块全部路由挂载 `require_any_role` —— 未登录返回 `401`，
孩子平板与家长 Cookie 均可访问；家长专属的确认/退回接口不在此模块。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.auth.security import require_any_role
from app.db import session_scope
from app.schemas.homework import HomeworkItemOut, KidHomeworkListOut
from app.services import homework_service

router = APIRouter(prefix="/api/kid", tags=["kid-homework"])


@router.get(
    "/homeworks",
    response_model=KidHomeworkListOut,
    summary="孩子端今日有效作业看板（含四态统计与轮询增量锚点）",
)
def list_kid_homeworks(
    _role: str = Depends(require_any_role),
) -> KidHomeworkListOut:
    with session_scope() as session:
        payload = homework_service.list_kid_homeworks(session)
    return KidHomeworkListOut.model_validate(payload)


@router.post(
    "/homeworks/{item_id}/mark-done",
    response_model=HomeworkItemOut,
    summary="孩子点击“我做完啦”：pending/rework → waiting_confirm",
)
def mark_homework_done(
    item_id: int,
    _role: str = Depends(require_any_role),
) -> HomeworkItemOut:
    with session_scope() as session:
        payload = homework_service.mark_homework_done(session, item_id)
    return HomeworkItemOut.model_validate(payload)


@router.post(
    "/homeworks/{item_id}/unmark",
    response_model=HomeworkItemOut,
    summary="孩子撤回打卡：waiting_confirm → pending",
)
def unmark_homework_done(
    item_id: int,
    _role: str = Depends(require_any_role),
) -> HomeworkItemOut:
    with session_scope() as session:
        payload = homework_service.unmark_homework_done(session, item_id)
    return HomeworkItemOut.model_validate(payload)


__all__ = ["router"]
