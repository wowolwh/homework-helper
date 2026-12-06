"""T1.2 研发自检：家长端媒体上传/读取、图文投喂解析、失败重试与作业 CRUD。

运行方式（在 src/backend/ 下）：
    pytest -v tests/test_foundation_and_auth.py tests/test_parent_homework_api.py

覆盖 docs/Spec/T1.2-parent-homework-api.md 第 4 节要求的全部场景：
1. 未登录 / 孩子角色的 401 / 403 权限矩阵；
2. media_files 受控上传、流式读取与路径穿越防护；
3. mock 模式图文投喂入库、`__MOCK_EMPTY__` / `__MOCK_FAIL__` 降级与 /retry 恢复；
4. 作业新建 / 编辑（含配图增删）/ 删除级联与 due_date < assigned_date 校验。
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.ai.base import VisionParserError, VisionParserTimeoutError
from app.ai.providers import (
    MockVisionParser,
    OpenAICompatibleVisionParser,
    build_vision_parser,
)
from app.config import Settings
from app.db import get_engine
from app.main import create_app
from app.models.entities import CHINA_TZ
from app.services.media_service import MediaValidationError, storage_path_to_file

PARENT_PASSWORD = "t12-parent-pass"
KID_ACCESS_TOKEN = "t12-kid-token"
COOKIE_SECRET = "t12-cookie-secret-0123456789abcdef"

# 1x1 透明 PNG（真实二进制，仅用于校验字节流与 Content-Type）
PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)
JPEG_BYTES = b"\xff\xd8\xff\xe0" + b"unit-test-jpeg" + b"\xff\xd9"
WEBP_BYTES = b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"unit-test-webp"
GIF_BYTES = b"GIF89a" + b"unit-test-gif"

HOMEWORK_ITEM_FIELDS = {
    "id",
    "submission_id",
    "subject",
    "content",
    "homework_type",
    "assigned_date",
    "due_date",
    "status",
    "sort_order",
    "kid_marked_at",
    "parent_confirmed_at",
    "created_at",
    "updated_at",
    "media_files",
}
ITEM_MEDIA_FIELDS = {
    "id",
    "original_name",
    "mime_type",
    "file_size",
    "url",
    "display_order",
}


# --------------------------------------------------------------------------- #
# 夹具与通用辅助
# --------------------------------------------------------------------------- #
@pytest.fixture()
def app_settings(tmp_path: Path) -> Settings:
    return Settings(
        app_env="test",
        data_dir=tmp_path / "data",
        cookie_secret=COOKIE_SECRET,
        cookie_secure=False,
        parent_password=PARENT_PASSWORD,
        kid_access_token=KID_ACCESS_TOKEN,
        ai_provider="mock",
        ai_api_key="",
    )


@pytest.fixture()
def app(app_settings: Settings):
    return create_app(app_settings)


@pytest.fixture()
def client(app):
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def db_engine(client):  # noqa: ARG001 - client 触发 lifespan 初始化数据库
    return get_engine()


def today_iso() -> str:
    return datetime.now(CHINA_TZ).date().isoformat()


def shift_days(days: int) -> str:
    return (datetime.now(CHINA_TZ).date() + timedelta(days=days)).isoformat()


def login_parent(client: TestClient) -> None:
    response = client.post(
        "/api/auth/parent/login", json={"password": PARENT_PASSWORD}
    )
    assert response.status_code == 200, response.text


def activate_kid(client: TestClient) -> None:
    client.cookies.clear()
    response = client.post("/api/auth/kid/activate", json={"token": KID_ACCESS_TOKEN})
    assert response.status_code == 200, response.text


def png_file(name: str = "homework.png"):
    return ("files", (name, PNG_BYTES, "image/png"))


def upload_images(
    client: TestClient, count: int = 1, prefix: str = "hw"
) -> list[dict]:
    files = [png_file(f"{prefix}-{index}.png") for index in range(count)]
    response = client.post("/api/parent/media/upload", files=files)
    assert response.status_code == 200, response.text
    return response.json()["items"]


def scalar(db_engine, sql: str, params: dict | None = None):
    with db_engine.connect() as conn:
        return conn.execute(text(sql), params or {}).scalar()


# --------------------------------------------------------------------------- #
# 1. 权限矩阵：未登录 401 / 孩子 403
# --------------------------------------------------------------------------- #
PARENT_WRITE_REQUESTS = [
    ("POST", "/api/parent/media/upload", None),
    ("POST", "/api/parent/submissions", None),
    ("POST", "/api/parent/submissions/1/retry", None),
    ("GET", "/api/parent/homeworks", None),
    (
        "POST",
        "/api/parent/homeworks",
        {"subject": "数学", "content": "口算", "media_file_ids": []},
    ),
    (
        "PUT",
        "/api/parent/homeworks/1",
        {"subject": "数学", "content": "口算", "media_file_ids": []},
    ),
    ("DELETE", "/api/parent/homeworks/1", None),
]


@pytest.mark.parametrize("method,path,body", PARENT_WRITE_REQUESTS)
def test_parent_endpoints_reject_anonymous(client, method, path, body) -> None:
    response = client.request(method, path, json=body)
    assert response.status_code == 401, f"{method} {path} -> {response.status_code}"


@pytest.mark.parametrize("method,path,body", PARENT_WRITE_REQUESTS)
def test_parent_endpoints_forbid_kid(client, method, path, body) -> None:
    activate_kid(client)
    response = client.request(method, path, json=body)
    assert response.status_code == 403, f"{method} {path} -> {response.status_code}"


def test_media_read_permission_matrix(client) -> None:
    login_parent(client)
    media_id = upload_images(client, count=1)[0]["id"]

    # 未登录 401
    client.cookies.clear()
    assert client.get(f"/api/media/{media_id}").status_code == 401

    # 家长 / 孩子均可读取 200
    login_parent(client)
    assert client.get(f"/api/media/{media_id}").status_code == 200

    activate_kid(client)
    assert client.get(f"/api/media/{media_id}").status_code == 200


# --------------------------------------------------------------------------- #
# 2. 媒体上传与流式读取
# --------------------------------------------------------------------------- #
def test_media_upload_writes_file_and_returns_contract(client, app_settings) -> None:
    login_parent(client)
    response = client.post(
        "/api/parent/media/upload",
        files=[
            png_file("语文.png"),
            ("files", ("数学.jpg", JPEG_BYTES, "image/jpeg")),
        ],
    )
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert len(items) == 2

    for item in items:
        assert set(item) == {
            "id",
            "original_name",
            "mime_type",
            "file_size",
            "url",
        }
        assert item["url"] == f"/api/media/{item['id']}"
        assert item["file_size"] > 0
        assert isinstance(item["id"], int)

    assert items[0]["original_name"] == "语文.png"
    assert items[0]["mime_type"] == "image/png"
    assert items[1]["original_name"] == "数学.jpg"
    assert items[1]["mime_type"] == "image/jpeg"

    # 物理文件落在 {DATA_DIR}/uploads/images/YYYY-MM-DD/ 下
    stored = list((app_settings.uploads_images_dir).rglob("*"))
    stored_files = [path for path in stored if path.is_file()]
    assert len(stored_files) == 2
    assert PNG_BYTES in [path.read_bytes() for path in stored_files]

    # 数据库元数据与二进制内容一致（sha256 / file_size / 相对路径）
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                "SELECT storage_path, mime_type, file_size, sha256 "
                "FROM media_files WHERE id=:id"
            ),
            {"id": items[0]["id"]},
        ).one()
    assert row.storage_path.startswith("images/")
    assert row.storage_path.endswith(".png")
    assert row.mime_type == "image/png"
    assert row.file_size == len(PNG_BYTES)
    assert row.sha256 == hashlib.sha256(PNG_BYTES).hexdigest()


@pytest.mark.parametrize(
    "name,payload,mime",
    [
        ("a.jpg", JPEG_BYTES, "image/jpeg"),
        ("b.png", PNG_BYTES, "image/png"),
        ("c.webp", WEBP_BYTES, "image/webp"),
        ("d.gif", GIF_BYTES, "image/gif"),
    ],
)
def test_media_upload_accepts_allowed_types(client, name, payload, mime) -> None:
    login_parent(client)
    response = client.post(
        "/api/parent/media/upload", files=[("files", (name, payload, mime))]
    )
    assert response.status_code == 200, response.text
    assert response.json()["items"][0]["mime_type"] == mime


def test_media_stream_read_returns_binary_and_content_type(client) -> None:
    login_parent(client)
    media_id = upload_images(client, count=1)[0]["id"]

    response = client.get(f"/api/media/{media_id}")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.content == PNG_BYTES


def test_media_upload_rejects_invalid_input(client) -> None:
    login_parent(client)

    no_file = client.post("/api/parent/media/upload")
    assert no_file.status_code == 400

    text_file = client.post(
        "/api/parent/media/upload",
        files=[("files", ("note.txt", b"not an image", "text/plain"))],
    )
    assert text_file.status_code == 400
    assert "图片" in text_file.json()["detail"]

    oversize = client.post(
        "/api/parent/media/upload",
        files=[
            (
                "files",
                ("huge.png", b"\x00" * (10 * 1024 * 1024 + 1), "image/png"),
            )
        ],
    )
    assert oversize.status_code == 400
    assert "10MB" in oversize.json()["detail"]

    empty = client.post(
        "/api/parent/media/upload",
        files=[("files", ("empty.png", b"", "image/png"))],
    )
    assert empty.status_code == 400


def test_media_read_blocks_path_traversal_and_missing_rows(
    client, db_engine, app_settings
) -> None:
    login_parent(client)

    secret = app_settings.data_dir / "secret.txt"
    secret.parent.mkdir(parents=True, exist_ok=True)
    secret.write_text("top-secret", encoding="utf-8")

    with db_engine.begin() as conn:
        result = conn.execute(
            text(
                "INSERT INTO media_files "
                "(submission_id, original_name, storage_path, mime_type, "
                " file_size, sha256, created_at) "
                "VALUES (NULL, 'secret.png', '../secret.txt', 'image/png', "
                " 10, :sha, '2026-12-06T09:00:00+08:00')"
            ),
            {"sha": "0" * 64},
        )
        traversal_id = int(result.lastrowid)

    assert client.get(f"/api/media/{traversal_id}").status_code == 404
    assert client.get("/api/media/999999").status_code == 404

    # 服务层对绝对路径同样拒绝
    with pytest.raises(MediaValidationError):
        storage_path_to_file(app_settings, "C:/Windows/win.ini")
    with pytest.raises(MediaValidationError):
        storage_path_to_file(app_settings, "../../etc/passwd")


# --------------------------------------------------------------------------- #
# 3. 投喂解析与失败重试
# --------------------------------------------------------------------------- #
def test_submission_requires_text_or_image(client) -> None:
    login_parent(client)
    response = client.post("/api/parent/submissions")
    assert response.status_code == 400
    assert response.json() == {"detail": "请至少输入文字或上传一张图片"}


def test_submission_with_text_and_images_parses_and_links(client, db_engine) -> None:
    login_parent(client)
    raw_text = "今日作业：\n数学：口算 20 题\n语文：朗读第 3 课并背诵古诗"

    response = client.post(
        "/api/parent/submissions",
        data={"raw_text": raw_text},
        files=[png_file("语文.png"), png_file("数学.png")],
    )
    assert response.status_code == 200, response.text
    body = response.json()

    submission = body["submission"]
    assert submission["parse_status"] == "parsed"
    assert submission["error_message"] is None
    assert submission["raw_text"] == raw_text
    assert submission["created_at"]
    assert set(submission) == {
        "id",
        "raw_text",
        "parse_status",
        "error_message",
        "created_at",
    }

    media_files = body["media_files"]
    assert len(media_files) == 2
    assert all(item["url"] == f"/api/media/{item['id']}" for item in media_files)

    items = body["homework_items"]
    assert len(items) == 2
    assert {item["subject"] for item in items} == {"数学", "语文"}
    assert [item["content"] for item in items] == ["口算 20 题", "朗读第 3 课并背诵古诗"]
    for index, item in enumerate(items):
        assert set(item) == HOMEWORK_ITEM_FIELDS
        assert item["assigned_date"] == today_iso()
        assert item["due_date"] >= item["assigned_date"]
        assert item["homework_type"] == "daily"
        assert item["status"] == "pending"
        assert item["sort_order"] == index
        assert item["submission_id"] == submission["id"]

    # 图片全部绑定到首条作业，display_order 按上传顺序
    assert len(items[0]["media_files"]) == 2
    assert [media["display_order"] for media in items[0]["media_files"]] == [0, 1]
    assert set(items[0]["media_files"][0]) == ITEM_MEDIA_FIELDS
    assert items[1]["media_files"] == []

    # 数据库事实核对
    assert (
        scalar(
            db_engine,
            "SELECT parse_status FROM raw_submissions WHERE id=:id",
            {"id": submission["id"]},
        )
        == "parsed"
    )
    assert (
        scalar(
            db_engine,
            "SELECT COUNT(*) FROM homework_item_media WHERE homework_item_id=:id",
            {"id": items[0]["id"]},
        )
        == 2
    )
    assert (
        scalar(
            db_engine,
            "SELECT COUNT(*) FROM media_files WHERE submission_id=:id",
            {"id": submission["id"]},
        )
        == 2
    )


def test_submission_mock_empty_keeps_media(client, db_engine) -> None:
    login_parent(client)
    response = client.post(
        "/api/parent/submissions",
        data={"raw_text": "__MOCK_EMPTY__ 今天的作业"},
        files=[png_file("empty.png")],
    )
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["submission"]["parse_status"] == "empty"
    assert body["submission"]["error_message"] == "未识别出明确的作业条目"
    assert body["homework_items"] == []
    assert len(body["media_files"]) == 1

    media_id = body["media_files"][0]["id"]
    assert (
        scalar(
            db_engine,
            "SELECT submission_id FROM media_files WHERE id=:id",
            {"id": media_id},
        )
        == body["submission"]["id"]
    )


def test_submission_mock_fail_then_retry_recovers(client, db_engine) -> None:
    login_parent(client)
    failed = client.post(
        "/api/parent/submissions",
        data={"raw_text": "__MOCK_FAIL__ 语文作业"},
        files=[png_file("fail.png")],
    )
    assert failed.status_code == 200, failed.text
    failed_body = failed.json()

    assert failed_body["submission"]["parse_status"] == "failed"
    assert failed_body["submission"]["error_message"].startswith("作业解析失败：")
    assert "超时" in failed_body["submission"]["error_message"]
    assert failed_body["homework_items"] == []
    assert len(failed_body["media_files"]) == 1
    submission_id = failed_body["submission"]["id"]

    # 直接重试：mock 把超时模拟为一次性瞬时故障，重试即恢复并保留图片关联
    retry_same = client.post(f"/api/parent/submissions/{submission_id}/retry")
    assert retry_same.status_code == 200, retry_same.text
    recovered = retry_same.json()
    assert recovered["submission"]["parse_status"] == "parsed"
    assert recovered["submission"]["raw_text"] == "__MOCK_FAIL__ 语文作业"
    assert len(recovered["homework_items"]) == 1
    assert recovered["homework_items"][0]["subject"] == "语文"
    assert len(recovered["homework_items"][0]["media_files"]) == 1
    assert len(recovered["media_files"]) == 1

    # 也可用新文本覆盖原文后重试
    retry_ok = client.post(
        f"/api/parent/submissions/{submission_id}/retry",
        data={"raw_text": "数学：口算 30 题"},
    )
    assert retry_ok.status_code == 200, retry_ok.text
    ok_body = retry_ok.json()
    assert ok_body["submission"]["parse_status"] == "parsed"
    assert ok_body["submission"]["error_message"] is None
    assert ok_body["submission"]["raw_text"] == "数学：口算 30 题"
    assert len(ok_body["homework_items"]) == 1
    assert ok_body["homework_items"][0]["subject"] == "数学"
    assert len(ok_body["homework_items"][0]["media_files"]) == 1
    assert len(ok_body["media_files"]) == 1

    # 重试是幂等的：再跑一次不会产生重复作业
    repeat = client.post(f"/api/parent/submissions/{submission_id}/retry")
    assert repeat.status_code == 200
    assert len(repeat.json()["homework_items"]) == 1
    assert (
        scalar(
            db_engine,
            "SELECT COUNT(*) FROM homework_items WHERE submission_id=:id",
            {"id": submission_id},
        )
        == 1
    )


def test_submission_retry_missing_returns_404(client) -> None:
    login_parent(client)
    assert client.post("/api/parent/submissions/999999/retry").status_code == 404


def test_submission_rejects_invalid_image(client) -> None:
    login_parent(client)
    response = client.post(
        "/api/parent/submissions",
        data={"raw_text": "数学：口算"},
        files=[("files", ("bad.txt", b"not-image", "text/plain"))],
    )
    assert response.status_code == 400


# --------------------------------------------------------------------------- #
# 4. 作业 CRUD
# --------------------------------------------------------------------------- #
def test_homework_crud_lifecycle(client, db_engine) -> None:
    login_parent(client)
    media_items = upload_images(client, count=2, prefix="crud")
    first_id, second_id = media_items[0]["id"], media_items[1]["id"]

    created = client.post(
        "/api/parent/homeworks",
        json={
            "subject": "语文",
            "content": "默写第 5 课生字",
            "homework_type": "daily",
            "media_file_ids": [first_id],
        },
    )
    assert created.status_code == 201, created.text
    item = created.json()
    assert set(item) == HOMEWORK_ITEM_FIELDS
    assert item["submission_id"] is None
    assert item["subject"] == "语文"
    assert item["status"] == "pending"
    assert item["assigned_date"] == today_iso()
    assert item["due_date"] == item["assigned_date"]
    assert [media["id"] for media in item["media_files"]] == [first_id]
    assert item["media_files"][0]["display_order"] == 0
    item_id = item["id"]

    listed = client.get("/api/parent/homeworks")
    assert listed.status_code == 200
    listed_body = listed.json()
    assert listed_body["date"] == today_iso()
    assert item_id in [entry["id"] for entry in listed_body["items"]]

    updated = client.put(
        f"/api/parent/homeworks/{item_id}",
        json={
            "subject": "数学",
            "content": "口算 50 题",
            "homework_type": "daily",
            "assigned_date": today_iso(),
            "due_date": shift_days(2),
            "media_file_ids": [second_id, first_id],
        },
    )
    assert updated.status_code == 200, updated.text
    updated_item = updated.json()
    assert updated_item["subject"] == "数学"
    assert updated_item["content"] == "口算 50 题"
    assert updated_item["due_date"] == shift_days(2)
    assert [media["id"] for media in updated_item["media_files"]] == [
        second_id,
        first_id,
    ]
    assert [media["display_order"] for media in updated_item["media_files"]] == [0, 1]
    assert updated_item["updated_at"] >= item["updated_at"]

    # 增删配图：清空关联但保留 media_files 原图记录
    cleared = client.put(
        f"/api/parent/homeworks/{item_id}",
        json={
            "subject": "数学",
            "content": "口算 50 题",
            "due_date": shift_days(2),
            "media_file_ids": [],
        },
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["media_files"] == []
    assert (
        scalar(
            db_engine,
            "SELECT COUNT(*) FROM homework_item_media WHERE homework_item_id=:id",
            {"id": item_id},
        )
        == 0
    )
    assert (
        scalar(
            db_engine,
            "SELECT COUNT(*) FROM media_files WHERE id IN (:a, :b)",
            {"a": first_id, "b": second_id},
        )
        == 2
    )

    deleted = client.delete(f"/api/parent/homeworks/{item_id}")
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True, "id": item_id}

    remaining = client.get("/api/parent/homeworks").json()["items"]
    assert item_id not in [entry["id"] for entry in remaining]
    assert client.delete(f"/api/parent/homeworks/{item_id}").status_code == 404
    assert client.put(
        f"/api/parent/homeworks/{item_id}",
        json={"subject": "数学", "content": "口算"},
    ).status_code == 404


def test_homework_update_can_rebind_and_cascade_delete(client, db_engine) -> None:
    login_parent(client)
    media_id = upload_images(client, count=1, prefix="cascade")[0]["id"]

    created = client.post(
        "/api/parent/homeworks",
        json={
            "subject": "英语",
            "content": "跟读 Unit 2",
            "media_file_ids": [media_id],
        },
    )
    item_id = created.json()["id"]
    assert (
        scalar(
            db_engine,
            "SELECT COUNT(*) FROM homework_item_media WHERE homework_item_id=:id",
            {"id": item_id},
        )
        == 1
    )

    assert client.delete(f"/api/parent/homeworks/{item_id}").status_code == 200

    # 删除作业后关联行级联清理，媒体原图记录保留
    assert (
        scalar(
            db_engine,
            "SELECT COUNT(*) FROM homework_item_media WHERE homework_item_id=:id",
            {"id": item_id},
        )
        == 0
    )
    assert (
        scalar(
            db_engine,
            "SELECT COUNT(*) FROM media_files WHERE id=:id",
            {"id": media_id},
        )
        == 1
    )


def test_due_date_before_assigned_date_is_rejected(client) -> None:
    login_parent(client)
    response = client.post(
        "/api/parent/homeworks",
        json={
            "subject": "语文",
            "content": "预习课文",
            "assigned_date": "2026-12-10",
            "due_date": "2026-12-09",
        },
    )
    assert response.status_code == 400
    assert response.json() == {"detail": "截止日期不能早于布置日期"}

    created = client.post(
        "/api/parent/homeworks",
        json={
            "subject": "语文",
            "content": "预习课文",
            "assigned_date": "2026-12-10",
            "due_date": "2026-12-10",
        },
    )
    assert created.status_code == 201
    item_id = created.json()["id"]

    invalid_update = client.put(
        f"/api/parent/homeworks/{item_id}",
        json={
            "subject": "语文",
            "content": "预习课文",
            "assigned_date": "2026-12-10",
            "due_date": "2026-12-01",
        },
    )
    assert invalid_update.status_code == 400


def test_homework_invalid_payloads(client) -> None:
    login_parent(client)

    blank = client.post(
        "/api/parent/homeworks", json={"subject": "   ", "content": "口算"}
    )
    assert blank.status_code == 422

    bad_date = client.post(
        "/api/parent/homeworks",
        json={
            "subject": "数学",
            "content": "口算",
            "assigned_date": "2026-13-01",
        },
    )
    assert bad_date.status_code == 422

    unknown_media = client.post(
        "/api/parent/homeworks",
        json={
            "subject": "数学",
            "content": "口算",
            "media_file_ids": [999999],
        },
    )
    assert unknown_media.status_code == 400

    bad_query = client.get("/api/parent/homeworks?date=2026/12/06")
    assert bad_query.status_code == 400


def test_weekly_homework_listing_rules(client) -> None:
    login_parent(client)
    created = client.post(
        "/api/parent/homeworks",
        json={
            "subject": "英语",
            "content": "周末背诵 Unit 3 单词",
            "homework_type": "weekly",
            "assigned_date": today_iso(),
            "due_date": shift_days(3),
        },
    )
    assert created.status_code == 201, created.text
    item_id = created.json()["id"]
    assert created.json()["homework_type"] == "weekly"

    in_range = client.get(f"/api/parent/homeworks?date={shift_days(1)}")
    assert in_range.status_code == 200
    assert item_id in [entry["id"] for entry in in_range.json()["items"]]

    out_of_range = client.get(f"/api/parent/homeworks?date={shift_days(10)}")
    assert item_id not in [entry["id"] for entry in out_of_range.json()["items"]]

    # 已完成的周作业不再出现在跨天列表里
    login_parent(client)
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE homework_items SET status='completed' WHERE id=:id"),
            {"id": item_id},
        )
    completed_view = client.get(f"/api/parent/homeworks?date={shift_days(1)}")
    assert item_id not in [
        entry["id"] for entry in completed_view.json()["items"]
    ]


# --------------------------------------------------------------------------- #
# 5. AI 适配层单元自检（关键词、配置驱动、无 Key 报错）
# --------------------------------------------------------------------------- #
def test_mock_parser_keywords_and_subject_rules() -> None:
    parser = MockVisionParser()
    today = today_iso()

    parsed = asyncio.run(parser.parse("数学：口算 20 题", [], today))
    assert len(parsed) == 1
    assert parsed[0]["subject"] == "数学"
    assert parsed[0]["content"] == "口算 20 题"
    assert parsed[0]["homework_type"] == "daily"
    assert parsed[0]["due_date"] == today

    weekly = asyncio.run(parser.parse("英语：周末背诵单词", [], today))
    assert weekly[0]["homework_type"] == "weekly"
    assert weekly[0]["due_date"] == shift_days(3)

    assert asyncio.run(parser.parse("__MOCK_EMPTY__", [], today)) == []
    with pytest.raises(VisionParserTimeoutError):
        asyncio.run(parser.parse("__MOCK_FAIL__", [], today))

    # 重试视为瞬时故障恢复（is_retry=True），按剩余文本/图片继续解析
    recovered = asyncio.run(
        parser.parse("__MOCK_FAIL__ 语文作业", [], today, is_retry=True)
    )
    assert len(recovered) == 1
    assert recovered[0]["subject"] == "语文"
    image_recovered = asyncio.run(
        parser.parse("__MOCK_FAIL__", [Path("dummy.png")], today, is_retry=True)
    )
    assert len(image_recovered) == 1
    assert image_recovered[0]["image_indices"] == [0]


def test_parser_factory_uses_settings_without_hardcoded_model() -> None:
    mock_settings = Settings(app_env="test", ai_provider="mock")
    assert isinstance(build_vision_parser(mock_settings), MockVisionParser)

    settings = Settings(
        app_env="test",
        ai_provider="openai_compatible",
        ai_api_key="unit-key",
        ai_base_url="https://unit.example/v1/",
        ai_vision_model="unit-vision-model",
    )
    parser = build_vision_parser(settings)
    assert isinstance(parser, OpenAICompatibleVisionParser)
    assert parser.name == "openai_compatible"

    payload = parser._payload("数学：口算 20 题", [], "2026-12-06")
    assert payload["model"] == "unit-vision-model"
    assert parser._endpoint() == "https://unit.example/v1/chat/completions"

    dashscope = Settings(
        app_env="test", ai_provider="dashscope", ai_api_key="unit-key"
    )
    assert isinstance(build_vision_parser(dashscope), OpenAICompatibleVisionParser)

    no_key = Settings(app_env="test", ai_provider="dashscope", ai_api_key="")
    with pytest.raises(VisionParserError):
        asyncio.run(build_vision_parser(no_key).parse("数学", [], "2026-12-06"))


def test_ai_module_has_no_hardcoded_credentials() -> None:
    """业务代码不得出现真实模型名 / Key 常量。"""
    package_dir = Path(__file__).resolve().parents[1] / "app" / "ai"
    source = "\n".join(
        path.read_text(encoding="utf-8") for path in package_dir.glob("*.py")
    ).lower()
    for forbidden in ("sk-", "qwen-", "dashscope.aliyuncs.com/compatible-mode"):
        assert forbidden not in source, f"AI 适配层出现了硬编码内容: {forbidden}"
