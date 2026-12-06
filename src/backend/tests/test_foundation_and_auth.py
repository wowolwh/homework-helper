"""T1.1 研发自检：SQLite 四表/五索引/PRAGMA + 双角色 HMAC 签名 Cookie 鉴权。

运行方式（在 src/backend/ 下）：
    pytest -v tests/test_foundation_and_auth.py
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from starlette.requests import Request

from app.auth.security import (
    SESSION_COOKIE_NAME,
    create_session_token,
    require_any_role,
    require_parent,
)
from app.config import Settings
from app.db import get_engine
from app.main import create_app

PARENT_PASSWORD = "unit-test-parent-pass"
KID_ACCESS_TOKEN = "unit-test-kid-token"
COOKIE_SECRET = "unit-test-cookie-secret-0123456789abcdef"

EXPECTED_TABLES = {
    "raw_submissions",
    "media_files",
    "homework_items",
    "homework_item_media",
}
EXPECTED_INDEXES = {
    "idx_homework_assigned_status",
    "idx_homework_weekly_due",
    "idx_homework_status_assigned",
    "idx_media_submission",
    "idx_item_media_file",
}

HOMEWORK_DEFAULTS: dict[str, object] = {
    "submission_id": None,
    "subject": "语文",
    "content": "朗读第 3 课并背古诗",
    "homework_type": "daily",
    "assigned_date": "2026-12-06",
    "due_date": "2026-12-06",
    "status": "pending",
    "sort_order": 0,
    "created_at": "2026-12-06T09:00:00+08:00",
    "updated_at": "2026-12-06T09:00:00+08:00",
}

INSERT_HOMEWORK = text(
    """
    INSERT INTO homework_items (
        submission_id, subject, content, homework_type,
        assigned_date, due_date, status, sort_order, created_at, updated_at
    ) VALUES (
        :submission_id, :subject, :content, :homework_type,
        :assigned_date, :due_date, :status, :sort_order, :created_at, :updated_at
    )
    """
)

INSERT_MEDIA = text(
    """
    INSERT INTO media_files (
        submission_id, original_name, storage_path, mime_type, file_size, sha256, created_at
    ) VALUES (
        :submission_id, :original_name, :storage_path, :mime_type, :file_size, :sha256, :created_at
    )
    """
)


# --------------------------------------------------------------------------- #
# 夹具：每个用例独立临时 DATA_DIR / 独立 app / 独立限流器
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


# --------------------------------------------------------------------------- #
# 数据库辅助函数
# --------------------------------------------------------------------------- #
def _insert_homework_item(conn, **overrides) -> int:
    payload = {**HOMEWORK_DEFAULTS, **overrides}
    result = conn.execute(INSERT_HOMEWORK, payload)
    return int(result.lastrowid)


def _insert_media(conn, submission_id: int | None = None, name: str = "a.jpg") -> int:
    result = conn.execute(
        INSERT_MEDIA,
        {
            "submission_id": submission_id,
            "original_name": name,
            "storage_path": f"images/{name}",
            "mime_type": "image/jpeg",
            "file_size": 2048,
            "sha256": "0" * 64,
            "created_at": "2026-12-06T09:00:00+08:00",
        },
    )
    return int(result.lastrowid)


def _table_sql(conn, table: str) -> str:
    return conn.exec_driver_sql(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).scalar_one()


# --------------------------------------------------------------------------- #
# 1. 数据库初始化：目录、PRAGMA、四表、五索引
# --------------------------------------------------------------------------- #
def test_startup_creates_data_directories(client, app_settings: Settings) -> None:
    assert (app_settings.data_dir / "db").is_dir()
    assert (app_settings.data_dir / "uploads" / "images").is_dir()
    assert (app_settings.data_dir / "cache" / "tts").is_dir()
    assert app_settings.db_path.is_file()


def test_sqlite_pragmas_are_enforced(db_engine) -> None:
    with db_engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA journal_mode;").scalar_one().lower() == "wal"
        assert conn.exec_driver_sql("PRAGMA foreign_keys;").scalar_one() == 1
        assert conn.exec_driver_sql("PRAGMA busy_timeout;").scalar_one() == 5000


def test_four_tables_and_five_indexes_exist(db_engine) -> None:
    with db_engine.connect() as conn:
        tables = {
            row[0]
            for row in conn.exec_driver_sql(
                "SELECT name FROM sqlite_master "
                "WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        }
        indexes = {
            row[0]
            for row in conn.exec_driver_sql(
                "SELECT name FROM sqlite_master "
                "WHERE type='index' AND name NOT LIKE 'sqlite_%'"
            )
        }

    assert EXPECTED_TABLES <= tables, f"缺少数据表: {EXPECTED_TABLES - tables}"
    assert EXPECTED_INDEXES <= indexes, f"缺少索引: {EXPECTED_INDEXES - indexes}"

    # 自增主键必须显式使用 AUTOINCREMENT（防止 rowid 复用）
    with db_engine.connect() as conn:
        for table in ("raw_submissions", "media_files", "homework_items"):
            assert "AUTOINCREMENT" in _table_sql(conn, table).upper(), table


def test_schema_columns_match_database_schema(db_engine) -> None:
    expected_columns = {
        "raw_submissions": {
            "id",
            "raw_text",
            "parse_status",
            "error_message",
            "created_at",
        },
        "media_files": {
            "id",
            "submission_id",
            "original_name",
            "storage_path",
            "mime_type",
            "file_size",
            "sha256",
            "created_at",
        },
        "homework_items": {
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
        },
        "homework_item_media": {
            "homework_item_id",
            "media_file_id",
            "display_order",
        },
    }
    with db_engine.connect() as conn:
        for table, columns in expected_columns.items():
            rows = conn.exec_driver_sql(f"PRAGMA table_info({table})").fetchall()
            actual = {row[1] for row in rows}
            assert actual == columns, f"{table} 字段不一致: {actual ^ columns}"


def test_column_defaults_are_applied(db_engine) -> None:
    with db_engine.begin() as conn:
        submission_id = conn.execute(
            text(
                "INSERT INTO raw_submissions (created_at) "
                "VALUES ('2026-12-06T09:00:00+08:00')"
            )
        ).lastrowid
        item_id = conn.execute(
            text(
                "INSERT INTO homework_items "
                "(subject, content, assigned_date, due_date, created_at, updated_at) "
                "VALUES ('数学', '口算 20 题', '2026-12-06', '2026-12-06', "
                "'2026-12-06T09:00:00+08:00', '2026-12-06T09:00:00+08:00')"
            )
        ).lastrowid

    with db_engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT parse_status FROM raw_submissions WHERE id=:id"),
                {"id": submission_id},
            ).scalar_one()
            == "pending"
        )
        row = conn.execute(
            text(
                "SELECT homework_type, status, sort_order FROM homework_items WHERE id=:id"
            ),
            {"id": item_id},
        ).one()
    assert tuple(row) == ("daily", "pending", 0)


# --------------------------------------------------------------------------- #
# 2. CHECK 约束、外键与级联行为
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"status": "unknown"}, id="invalid-status"),
        pytest.param({"homework_type": "monthly"}, id="invalid-homework-type"),
        pytest.param({"subject": "   "}, id="blank-subject"),
        pytest.param({"content": "  "}, id="blank-content"),
        pytest.param(
            {"assigned_date": "2026-12-06", "due_date": "2026-12-05"},
            id="due-before-assigned",
        ),
    ],
)
def test_homework_check_constraints_reject_invalid_rows(db_engine, overrides) -> None:
    with pytest.raises(IntegrityError):
        with db_engine.begin() as conn:
            _insert_homework_item(conn, **overrides)


def test_raw_submission_parse_status_check(db_engine) -> None:
    with pytest.raises(IntegrityError):
        with db_engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO raw_submissions (parse_status, created_at) "
                    "VALUES ('done', '2026-12-06T09:00:00+08:00')"
                )
            )


def test_media_file_size_check_and_unique_storage_path(db_engine) -> None:
    with pytest.raises(IntegrityError):
        with db_engine.begin() as conn:
            conn.execute(
                INSERT_MEDIA,
                {
                    "submission_id": None,
                    "original_name": "zero.jpg",
                    "storage_path": "images/zero.jpg",
                    "mime_type": "image/jpeg",
                    "file_size": 0,
                    "sha256": "a" * 64,
                    "created_at": "2026-12-06T09:00:00+08:00",
                },
            )

    with db_engine.begin() as conn:
        _insert_media(conn, name="dup.jpg")

    with pytest.raises(IntegrityError):
        with db_engine.begin() as conn:
            _insert_media(conn, name="dup.jpg")


def test_foreign_key_violation_is_rejected(db_engine) -> None:
    with pytest.raises(IntegrityError):
        with db_engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO homework_item_media "
                    "(homework_item_id, media_file_id, display_order) "
                    "VALUES (999999, 999999, 0)"
                )
            )


def test_cascade_and_set_null_rules(db_engine) -> None:
    with db_engine.begin() as conn:
        submission_id = conn.execute(
            text(
                "INSERT INTO raw_submissions (raw_text, parse_status, created_at) "
                "VALUES ('数学作业…', 'parsed', '2026-12-06T09:00:00+08:00')"
            )
        ).lastrowid
        media_id = _insert_media(conn, submission_id=submission_id, name="linked.jpg")
        item_id = _insert_homework_item(conn, submission_id=submission_id)
        conn.execute(
            text(
                "INSERT INTO homework_item_media "
                "(homework_item_id, media_file_id, display_order) VALUES (:i, :m, 0)"
            ),
            {"i": item_id, "m": media_id},
        )

    # 删除作业条目 → 关联行级联清除，媒体文件保留
    with db_engine.begin() as conn:
        conn.execute(text("DELETE FROM homework_items WHERE id=:id"), {"id": item_id})

    with db_engine.connect() as conn:
        assert (
            conn.execute(text("SELECT COUNT(*) FROM homework_item_media")).scalar_one()
            == 0
        )
        assert (
            conn.execute(
                text("SELECT COUNT(*) FROM media_files WHERE id=:id"), {"id": media_id}
            ).scalar_one()
            == 1
        )

    # 关联重建后删除媒体文件 → 关联行级联清除，作业条目保留
    with db_engine.begin() as conn:
        item2 = _insert_homework_item(conn, subject="英语", content="跟读 Unit 2")
        conn.execute(
            text(
                "INSERT INTO homework_item_media "
                "(homework_item_id, media_file_id, display_order) VALUES (:i, :m, 1)"
            ),
            {"i": item2, "m": media_id},
        )
        conn.execute(text("DELETE FROM media_files WHERE id=:id"), {"id": media_id})

    with db_engine.connect() as conn:
        assert (
            conn.execute(text("SELECT COUNT(*) FROM homework_item_media")).scalar_one()
            == 0
        )
        assert (
            conn.execute(
                text("SELECT COUNT(*) FROM homework_items WHERE id=:id"), {"id": item2}
            ).scalar_one()
            == 1
        )

    # 删除投喂批次 → media_files.submission_id 置 NULL（原图记录保留）
    with db_engine.begin() as conn:
        orphan_media = _insert_media(
            conn, submission_id=submission_id, name="orphan.jpg"
        )
        conn.execute(
            text("DELETE FROM raw_submissions WHERE id=:id"), {"id": submission_id}
        )

    with db_engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT submission_id FROM media_files WHERE id=:id"),
                {"id": orphan_media},
            ).scalar_one()
            is None
        )


# --------------------------------------------------------------------------- #
# 3. 健康检查
# --------------------------------------------------------------------------- #
def test_health_endpoint(client) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "ai_provider": "mock"}


# --------------------------------------------------------------------------- #
# 4. 家长登录 / 限流 / 登出 / 会话查询
# --------------------------------------------------------------------------- #
def test_parent_login_success_sets_cookie(client) -> None:
    response = client.post(
        "/api/auth/parent/login", json={"password": PARENT_PASSWORD}
    )
    assert response.status_code == 200
    assert response.json() == {"authenticated": True, "role": "parent"}

    set_cookie = response.headers["set-cookie"].lower()
    assert f"{SESSION_COOKIE_NAME}=" in set_cookie
    assert "httponly" in set_cookie
    assert "samesite=lax" in set_cookie
    assert "max-age=2592000" in set_cookie  # 30 天
    assert "secure" not in set_cookie

    assert client.cookies.get(SESSION_COOKIE_NAME)


def test_parent_login_wrong_password_returns_401(client) -> None:
    response = client.post("/api/auth/parent/login", json={"password": "not-the-pass"})
    assert response.status_code == 401
    assert response.json() == {"detail": "口令错误"}
    assert SESSION_COOKIE_NAME not in client.cookies


def test_parent_login_rate_limited_after_five_failures(client) -> None:
    for attempt in range(1, 6):
        response = client.post("/api/auth/parent/login", json={"password": "bad"})
        assert response.status_code == 401, f"第 {attempt} 次失败应为 401"

    blocked = client.post("/api/auth/parent/login", json={"password": "bad"})
    assert blocked.status_code == 429
    assert blocked.json() == {"detail": "尝试次数过多，请稍后再试"}

    # 锁定期内即使口令正确也保持 429
    still_blocked = client.post(
        "/api/auth/parent/login", json={"password": PARENT_PASSWORD}
    )
    assert still_blocked.status_code == 429


def test_parent_logout_clears_cookie(client) -> None:
    login = client.post("/api/auth/parent/login", json={"password": PARENT_PASSWORD})
    assert login.status_code == 200

    logout = client.post("/api/auth/parent/logout")
    assert logout.status_code == 200
    assert logout.json() == {"authenticated": False}
    assert SESSION_COOKIE_NAME not in client.cookies

    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json() == {"authenticated": False, "role": None}


def test_me_returns_anonymous_role_when_not_logged_in(client) -> None:
    response = client.get("/api/auth/me")
    assert response.status_code == 200
    assert response.json() == {"authenticated": False, "role": None}


def test_me_returns_parent_role_after_login(client) -> None:
    client.post("/api/auth/parent/login", json={"password": PARENT_PASSWORD})
    response = client.get("/api/auth/me")
    assert response.status_code == 200
    assert response.json() == {"authenticated": True, "role": "parent"}


def test_tampered_or_expired_cookie_is_rejected(client) -> None:
    client.cookies.set(SESSION_COOKIE_NAME, "tampered-token-value")
    assert client.get("/api/auth/me").json() == {
        "authenticated": False,
        "role": None,
    }
    assert client.get("/api/parent/kid-pairing").status_code == 401

    expired = create_session_token("parent", COOKIE_SECRET, -60)
    client.cookies.set(SESSION_COOKIE_NAME, expired)
    assert client.get("/api/auth/me").json() == {
        "authenticated": False,
        "role": None,
    }


# --------------------------------------------------------------------------- #
# 5. 孩子平板配对激活
# --------------------------------------------------------------------------- #
def test_kid_activate_success(client) -> None:
    response = client.post("/api/auth/kid/activate", json={"token": KID_ACCESS_TOKEN})
    assert response.status_code == 200
    assert response.json() == {"authenticated": True, "role": "kid"}

    set_cookie = response.headers["set-cookie"].lower()
    assert f"{SESSION_COOKIE_NAME}=" in set_cookie
    assert "httponly" in set_cookie
    assert "samesite=lax" in set_cookie
    assert "max-age=31536000" in set_cookie  # 365 天

    me = client.get("/api/auth/me")
    assert me.json() == {"authenticated": True, "role": "kid"}


def test_kid_activate_invalid_token_returns_401(client) -> None:
    response = client.post("/api/auth/kid/activate", json={"token": "wrong-token"})
    assert response.status_code == 401
    assert response.json() == {"detail": "配对口令无效"}
    assert SESSION_COOKIE_NAME not in client.cookies


# --------------------------------------------------------------------------- #
# 6. 家长专属接口：require_parent 守卫
# --------------------------------------------------------------------------- #
def _request_with_token(app, token: str | None) -> Request:
    headers = [] if token is None else [(b"cookie", f"{SESSION_COOKIE_NAME}={token}".encode())]
    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/",
        "raw_path": b"/",
        "query_string": b"",
        "root_path": "",
        "headers": headers,
        "client": ("testclient", 50000),
        "server": ("testserver", 80),
        "app": app,
    }
    return Request(scope)


def test_role_guards_return_role_and_enforce_401_403(app) -> None:
    parent_token = create_session_token("parent", COOKIE_SECRET, 60)
    kid_token = create_session_token("kid", COOKIE_SECRET, 60)

    # require_any_role：无 Cookie 401，家长/孩子均放行并返回角色名
    with pytest.raises(HTTPException) as anonymous:
        require_any_role(_request_with_token(app, None))
    assert anonymous.value.status_code == 401
    assert require_any_role(_request_with_token(app, parent_token)) == "parent"
    assert require_any_role(_request_with_token(app, kid_token)) == "kid"

    # require_parent：家长放行，孩子 403，未登录 401
    assert require_parent(_request_with_token(app, parent_token)) == "parent"
    with pytest.raises(HTTPException) as kid_forbidden:
        require_parent(_request_with_token(app, kid_token))
    assert kid_forbidden.value.status_code == 403
    with pytest.raises(HTTPException) as anonymous_parent:
        require_parent(_request_with_token(app, None))
    assert anonymous_parent.value.status_code == 401


def test_kid_pairing_requires_login(client) -> None:
    assert client.get("/api/parent/kid-pairing").status_code == 401


def test_kid_pairing_forbidden_for_kid_role(client) -> None:
    client.post("/api/auth/kid/activate", json={"token": KID_ACCESS_TOKEN})
    assert client.get("/api/parent/kid-pairing").status_code == 403


def test_kid_pairing_allowed_for_parent(client) -> None:
    client.post("/api/auth/parent/login", json={"password": PARENT_PASSWORD})
    response = client.get("/api/parent/kid-pairing")
    assert response.status_code == 200
    assert response.json() == {
        "token": KID_ACCESS_TOKEN,
        "pairing_path": f"/kid?token={KID_ACCESS_TOKEN}",
    }


# --------------------------------------------------------------------------- #
# 7. 配置模板完整性
# --------------------------------------------------------------------------- #
def test_env_example_declares_all_required_keys() -> None:
    env_example = Path(__file__).resolve().parents[2] / ".env.example"
    content = env_example.read_text(encoding="utf-8")
    required_keys = [
        "APP_ENV",
        "DATA_DIR",
        "COOKIE_SECRET",
        "COOKIE_SECURE",
        "PARENT_PASSWORD",
        "KID_ACCESS_TOKEN",
        "AI_PROVIDER",
        "AI_API_KEY",
        "AI_BASE_URL",
        "AI_VISION_MODEL",
        "AI_CHAT_MODEL",
        "AI_ASR_MODEL",
        "AI_TTS_MODEL",
        "AI_TTS_VOICE",
    ]
    for key in required_keys:
        assert f"{key}=" in content, f".env.example 缺少配置项: {key}"
