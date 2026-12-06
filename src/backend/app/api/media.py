"""受控媒体文件接口：家长上传图片、双角色受鉴权流式读取。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse

from app.auth.security import get_request_settings, require_any_role, require_parent
from app.db import session_scope
from app.models.entities import MediaFile
from app.schemas.homework import MediaUploadResponse
from app.services import media_service

router = APIRouter(prefix="/api", tags=["media"])

#: 单次最多上传 9 张（家长端一轮投喂的合理上限）
MAX_UPLOAD_FILES = 9


@router.post(
    "/parent/media/upload",
    response_model=MediaUploadResponse,
    summary="家长上传作业图片（单张或多张）",
)
async def upload_media(
    request: Request,
    files: list[UploadFile] | None = File(default=None),
    _role: str = Depends(require_parent),
) -> MediaUploadResponse:
    """校验 MIME/大小后落盘并写 `media_files`（`submission_id` 为空，供手动建作业配图）。"""
    settings = get_request_settings(request)
    uploads = files or []
    if not uploads:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="请至少上传一张图片"
        )
    if len(uploads) > MAX_UPLOAD_FILES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"单次最多上传 {MAX_UPLOAD_FILES} 张图片",
        )

    images = [
        media_service.IncomingImage(
            data=await upload.read(),
            filename=upload.filename or "",
            content_type=upload.content_type,
        )
        for upload in uploads
    ]

    try:
        with session_scope() as session:
            rows = media_service.persist_images(settings, session, images)
            items = [media_service.serialize_media(media) for media in rows]
    except media_service.MediaValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc

    return MediaUploadResponse(items=items)


@router.get("/media/{media_id}", summary="按媒体 ID 读取图片二进制流")
def read_media(
    media_id: int,
    request: Request,
    _role: str = Depends(require_any_role),
) -> FileResponse:
    """家长与已激活平板均可读取；路径穿越、记录或文件缺失统一 404。"""
    settings = get_request_settings(request)

    with session_scope() as session:
        media = session.get(MediaFile, media_id)
        if media is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="图片不存在"
            )
        try:
            path, mime_type = media_service.open_media_file(settings, media)
        except media_service.MediaValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="图片不存在"
            ) from exc

    return FileResponse(
        path,
        media_type=mime_type,
        headers={"Cache-Control": "private, max-age=86400"},
    )


__all__ = ["router"]
