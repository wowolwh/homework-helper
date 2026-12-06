"""受控媒体文件服务：MIME/大小校验、落盘、路径穿越防护与对外序列化。

存储约定（docs/facts/database-schema.md 3.2）：
- 物理文件落在 `{DATA_DIR}/uploads/images/YYYY-MM-DD/<uuid>.<ext>`；
- `media_files.storage_path` 保存相对 `{DATA_DIR}/uploads/` 的路径（如 `images/2026-12-06/xx.png`）。
"""

from __future__ import annotations

import hashlib
import os
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import Settings
from app.models.entities import CHINA_TZ, MediaFile, now_iso

#: 仅允许的图片 MIME → 落盘扩展名
ALLOWED_IMAGE_TYPES: dict[str, str] = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
}

#: 扩展名 → 声明缺失时的兜底 MIME
_MIME_BY_SUFFIX: dict[str, str] = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
}

MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 单文件 10MB
UPLOADS_SUBDIR = "uploads"
IMAGES_SUBDIR = "images"
_BUFFER_CHUNK = 64 * 1024


class MediaValidationError(ValueError):
    """媒体文件校验失败（MIME 不支持、超限、路径非法等），由路由转 400。"""


@dataclass(frozen=True, slots=True)
class IncomingImage:
    """路由层读入的单张上传图片（尚未落盘）。"""

    data: bytes
    filename: str
    content_type: str | None = None


@dataclass(frozen=True, slots=True)
class PreparedImage:
    """已通过校验、等待落盘的图片描述。"""

    mime_type: str
    extension: str
    sha256: str
    file_size: int
    original_name: str


# --------------------------------------------------------------------------- #
# 校验
# --------------------------------------------------------------------------- #
def _safe_original_name(filename: str | None) -> str:
    """只保留文件名本身，剔除客户端可能携带的相对/绝对路径。"""
    raw = (filename or "").strip().replace("\\", "/")
    name = os.path.basename(raw).strip()
    return name or "image"


def resolve_mime_type(declared: str | None, filename: str | None) -> str:
    """确定图片 MIME：优先可信声明，声明缺失时按扩展名兜底。"""
    normalized = (declared or "").split(";")[0].strip().lower()
    if normalized in ALLOWED_IMAGE_TYPES:
        return normalized

    # 某些客户端（含部分测试工具）不带 Content-Type，此时按扩展名兜底
    if normalized in {"", "application/octet-stream", "binary/octet-stream"}:
        suffix = Path(_safe_original_name(filename)).suffix.lower()
        fallback = _MIME_BY_SUFFIX.get(suffix)
        if fallback:
            return fallback

    raise MediaValidationError("仅支持 JPG / PNG / WebP / GIF 格式的图片")


def prepare_image(image: IncomingImage) -> PreparedImage:
    """校验单张图片并计算落盘所需元数据（不写盘、不写库）。"""
    mime_type = resolve_mime_type(image.content_type, image.filename)
    file_size = len(image.data)
    if file_size <= 0:
        raise MediaValidationError("图片文件为空，请重新选择")
    if file_size > MAX_IMAGE_BYTES:
        limit_mb = MAX_IMAGE_BYTES // (1024 * 1024)
        raise MediaValidationError(f"单张图片不能超过 {limit_mb}MB")
    return PreparedImage(
        mime_type=mime_type,
        extension=ALLOWED_IMAGE_TYPES[mime_type],
        sha256=hashlib.sha256(image.data).hexdigest(),
        file_size=file_size,
        original_name=_safe_original_name(image.filename),
    )


# --------------------------------------------------------------------------- #
# 落盘
# --------------------------------------------------------------------------- #
def _upload_root(settings: Settings) -> Path:
    return settings.data_dir / UPLOADS_SUBDIR


def _write_image(settings: Settings, prepared: PreparedImage, data: bytes) -> str:
    """写入 `uploads/images/YYYY-MM-DD/<uuid><ext>`，返回相对 uploads/ 的路径。"""
    date_dir = datetime.now(CHINA_TZ).strftime("%Y-%m-%d")
    target_dir = settings.uploads_images_dir / date_dir
    target_dir.mkdir(parents=True, exist_ok=True)

    filename = f"{uuid.uuid4().hex}{prepared.extension}"
    target = target_dir / filename
    with target.open("wb") as handle:
        for offset in range(0, len(data), _BUFFER_CHUNK):
            handle.write(data[offset : offset + _BUFFER_CHUNK])
    return f"{IMAGES_SUBDIR}/{date_dir}/{filename}"


def store_image(
    settings: Settings,
    session: Session,
    image: IncomingImage,
    *,
    submission_id: int | None = None,
) -> MediaFile:
    """校验 + 落盘 + 构造 `media_files` 行（由调用方决定事务提交时机）。"""
    prepared = prepare_image(image)
    storage_path = _write_image(settings, prepared, image.data)
    media = MediaFile(
        submission_id=submission_id,
        original_name=prepared.original_name,
        storage_path=storage_path,
        mime_type=prepared.mime_type,
        file_size=prepared.file_size,
        sha256=prepared.sha256,
        created_at=now_iso(),
    )
    session.add(media)
    session.flush()
    return media


def persist_images(
    settings: Settings,
    session: Session,
    images: list[IncomingImage],
    *,
    submission_id: int | None = None,
) -> list[MediaFile]:
    """批量落盘并写入媒体记录：先整体校验，再逐张写盘，避免半途失败留下脏记录。"""
    prepared = [(image, prepare_image(image)) for image in images]
    rows: list[MediaFile] = []
    for image, description in prepared:
        storage_path = _write_image(settings, description, image.data)
        media = MediaFile(
            submission_id=submission_id,
            original_name=description.original_name,
            storage_path=storage_path,
            mime_type=description.mime_type,
            file_size=description.file_size,
            sha256=description.sha256,
            created_at=now_iso(),
        )
        session.add(media)
        rows.append(media)
    session.flush()
    return rows


# --------------------------------------------------------------------------- #
# 读取与安全路径解析
# --------------------------------------------------------------------------- #
def storage_path_to_file(settings: Settings, storage_path: str) -> Path:
    """把数据库里的相对路径解析为绝对路径，阻断 `..` 与绝对路径穿越。"""
    root = _upload_root(settings).resolve()
    candidate = (root / storage_path).resolve()
    if candidate == root or not candidate.is_relative_to(root):
        raise MediaValidationError("非法的媒体文件路径")
    return candidate


def open_media_file(settings: Settings, media: MediaFile) -> tuple[Path, str]:
    """返回 (绝对路径, MIME)；文件缺失或路径非法时抛 `MediaValidationError`。"""
    try:
        path = storage_path_to_file(settings, media.storage_path)
    except (MediaValidationError, OSError, ValueError) as exc:
        raise MediaValidationError("非法的媒体文件路径") from exc
    if not path.is_file():
        raise MediaValidationError("媒体文件已丢失")
    return path, media.mime_type


# --------------------------------------------------------------------------- #
# 序列化
# --------------------------------------------------------------------------- #
def serialize_media(media: MediaFile) -> dict[str, object]:
    """上传接口 / 投喂响应使用的媒体视图（固定 5 字段）。"""
    return {
        "id": media.id,
        "original_name": media.original_name,
        "mime_type": media.mime_type,
        "file_size": media.file_size,
        "url": f"/api/media/{media.id}",
    }


def serialize_item_media(media: MediaFile, display_order: int) -> dict[str, object]:
    """作业条目内嵌配图视图（额外带 display_order）。"""
    payload = serialize_media(media)
    payload["display_order"] = display_order
    return payload


__all__ = [
    "ALLOWED_IMAGE_TYPES",
    "MAX_IMAGE_BYTES",
    "IncomingImage",
    "MediaValidationError",
    "open_media_file",
    "persist_images",
    "prepare_image",
    "resolve_mime_type",
    "serialize_item_media",
    "serialize_media",
    "storage_path_to_file",
    "store_image",
]
