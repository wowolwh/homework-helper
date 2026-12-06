"""T2.1 研发自检：孩子端看板、四态打卡状态机、家长二次确认与历史未结提醒。

运行方式（在 src/backend/ 下）：
    pytest -v tests/test_foundation_and_auth.py \
        tests/test_parent_homework_api.py tests/test_kid_and_confirm_api.py

覆盖 docs/Spec/T2.1-kid-and-confirm-api.md 第 4 节要求的全部场景：
1. 未登录 401、孩子越权访问家长确认接口 403；
2. pending → waiting_confirm → pending → waiting_confirm → rework →
   waiting_confirm → completed 完整四态闭环与 completed 后的 409 拦截；
3. 孩子端跨天查询口径与家长端 pending-history 召回/置顶；
4. T1.2-QA 两处轻量优化（图片下标映射方向、列表批量查媒体）。
"""

from __future__ import annotations

import base64
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.config import Settings
from app.db import get_engine
from app.main import create_app
from app.models.entities import CHINA_TZ

PARENT_PASSWORD = "t21-parent-pass"
KID_ACCESS_TOKEN = "t21-kid-token"
COOKIE_SECRET = "t21-cookie-secret-0123456789abcdef"

PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)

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
KID_LIST_FIELDS = {"date", "latest_updated_at", "summary", "items"}
SUMMARY_FIELDS = {"total", "pending", "rework", "waiting_confirm", "completed"}


# --------------------------------------------------------------------------- #
# 夹具与通用辅助
# --------------------------------------------------------------------------- #
@pytest.fixture()
def app_settings(tmp_path) -> Settings:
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
    client.cookies.clear()
    response = client.post(
        "/api/auth/parent/login", json={"password": PARENT_PASSWORD}
    )
    assert response.status_code == 200, response.text


def activate_kid(client: TestClient) -> None:
    client.cookies.clear()
    response = client.post("/api/auth/kid/activate", json={"token": KID_ACCESS_TOKEN})
    assert response.status_code == 200, response.text


def create_homework(client: TestClient, **overrides) -> dict:
    """以家长身份创建一条作业并返回响应体。"""
    payload = {
        "subject": "语文",
        "content": "朗读课文",
        "homework_type": "daily",
        "assigned_date": today_iso(),
        "due_date": today_iso(),
        "media_file_ids": [],
    }
    payload.update(overrides)
    response = client.post("/api/parent/homeworks", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def upload_image(client: TestClient, name: str = "kid.png") -> int:
    response = client.post(
        "/api/parent/media/upload",
        files=[("files", (name, PNG_BYTES, "image/png"))],
    )
    assert response.status_code == 200, response.text
    return int(response.json()["items"][0]["id"])


def kid_mark_done(client: TestClient, item_id: int):
    return client.post(f"/api/kid/homeworks/{item_id}/mark-done")


def kid_unmark(client: TestClient, item_id: int):
    return client.post(f"/api/kid/homeworks/{item_id}/unmark")


def parent_confirm(client: TestClient, item_id: int):
    return client.post(f"/api/parent/homeworks/{item_id}/confirm")


def parent_rework(client: TestClient, item_id: int):
    return client.post(f"/api/parent/homeworks/{item_id}/rework")


# --------------------------------------------------------------------------- #
# 1. 鉴权与越权矩阵
# --------------------------------------------------------------------------- #
def test_kid_endpoints_require_login(client) -> None:
    assert client.get("/api/kid/homeworks").status_code == 401
    assert client.post("/api/kid/homeworks/1/mark-done").status_code == 401
    assert client.post("/api/kid/homeworks/1/unmark").status_code == 401


def test_kid_endpoints_allow_kid_and_parent_cookie(client) -> None:
    login_parent(client)
    item = create_homework(client)

    # 孩子 Cookie 可访问孩子端三个接口
    activate_kid(client)
    listing = client.get("/api/kid/homeworks")
    assert listing.status_code == 200, listing.text
    assert item["id"] in [entry["id"] for entry in listing.json()["items"]]

    marked = kid_mark_done(client, item["id"])
    assert marked.status_code == 200, marked.text
    assert marked.json()["status"] == "waiting_confirm"

    unmarked = kid_unmark(client, item["id"])
    assert unmarked.status_code == 200, unmarked.text
    assert unmarked.json()["status"] == "pending"

    # 家长 Cookie 同样可访问孩子端只读看板（require_any_role）
    login_parent(client)
    assert client.get("/api/kid/homeworks").status_code == 200


@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", "/api/parent/homeworks/1/confirm"),
        ("POST", "/api/parent/homeworks/1/rework"),
        ("GET", "/api/parent/homeworks/pending-history"),
    ],
)
def test_parent_confirm_endpoints_reject_anonymous(client, method, path) -> None:
    assert client.request(method, path).status_code == 401


@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", "/api/parent/homeworks/1/confirm"),
        ("POST", "/api/parent/homeworks/1/rework"),
        ("GET", "/api/parent/homeworks/pending-history"),
    ],
)
def test_parent_confirm_endpoints_forbid_kid_cookie(client, method, path) -> None:
    activate_kid(client)
    assert client.request(method, path).status_code == 403


def test_kid_cookie_cannot_confirm_even_for_existing_item(client) -> None:
    login_parent(client)
    item = create_homework(client)
    activate_kid(client)

    assert parent_confirm(client, item["id"]).status_code == 403
    assert parent_rework(client, item["id"]).status_code == 403
    assert client.get("/api/parent/homeworks/pending-history").status_code == 403

    # 状态未被孩子越权修改
    login_parent(client)
    listing = client.get("/api/parent/homeworks").json()["items"]
    assert [entry["status"] for entry in listing if entry["id"] == item["id"]] == [
        "pending"
    ]


# --------------------------------------------------------------------------- #
# 2. 四态状态机闭环
# --------------------------------------------------------------------------- #
def test_full_four_state_lifecycle(client) -> None:
    login_parent(client)
    item = create_homework(client, subject="数学", content="口算 20 题")
    item_id = item["id"]
    assert item["status"] == "pending"
    assert item["kid_marked_at"] is None
    assert item["parent_confirmed_at"] is None

    # 1) 孩子打卡：pending → waiting_confirm
    activate_kid(client)
    marked = kid_mark_done(client, item_id)
    assert marked.status_code == 200, marked.text
    marked_body = marked.json()
    assert marked_body["status"] == "waiting_confirm"
    assert marked_body["kid_marked_at"] is not None
    assert marked_body["updated_at"] >= item["updated_at"]

    # 2) 重复打卡幂等：不刷新打卡时间
    repeated = kid_mark_done(client, item_id)
    assert repeated.status_code == 200
    assert repeated.json()["status"] == "waiting_confirm"
    assert repeated.json()["kid_marked_at"] == marked_body["kid_marked_at"]

    # 3) 孩子撤回：waiting_confirm → pending
    unmarked = kid_unmark(client, item_id)
    assert unmarked.status_code == 200, unmarked.text
    assert unmarked.json()["status"] == "pending"
    assert unmarked.json()["kid_marked_at"] is None

    # 4) 重复撤回幂等
    repeated_unmark = kid_unmark(client, item_id)
    assert repeated_unmark.status_code == 200
    assert repeated_unmark.json()["status"] == "pending"
    assert repeated_unmark.json()["kid_marked_at"] is None

    # 5) 再次打卡后家长退回重做：waiting_confirm → rework
    assert kid_mark_done(client, item_id).json()["status"] == "waiting_confirm"
    login_parent(client)
    reworked = parent_rework(client, item_id)
    assert reworked.status_code == 200, reworked.text
    reworked_body = reworked.json()
    assert reworked_body["status"] == "rework"
    assert reworked_body["kid_marked_at"] is None
    assert reworked_body["parent_confirmed_at"] is not None

    # 6) 孩子对 rework 再次打卡
    activate_kid(client)
    assert kid_mark_done(client, item_id).json()["status"] == "waiting_confirm"

    # 7) 家长确认完成：waiting_confirm → completed
    login_parent(client)
    confirmed = parent_confirm(client, item_id)
    assert confirmed.status_code == 200, confirmed.text
    confirmed_body = confirmed.json()
    assert confirmed_body["status"] == "completed"
    assert confirmed_body["parent_confirmed_at"] is not None
    assert confirmed_body["kid_marked_at"] is not None

    # 8) completed 后孩子打卡 / 撤回均 409
    activate_kid(client)
    blocked_mark = kid_mark_done(client, item_id)
    assert blocked_mark.status_code == 409
    assert blocked_mark.json() == {"detail": "这项作业爸妈已经确认完成啦"}

    blocked_unmark = kid_unmark(client, item_id)
    assert blocked_unmark.status_code == 409
    assert blocked_unmark.json() == {"detail": "爸妈已确认完成的作业不能撤回"}


def test_confirm_is_idempotent_and_rework_allows_redo(client) -> None:
    login_parent(client)
    item = create_homework(client)
    item_id = item["id"]

    # 家长可直接确认（不强制要求孩子先打卡）
    first = parent_confirm(client, item_id)
    assert first.status_code == 200
    assert first.json()["status"] == "completed"

    second = parent_confirm(client, item_id)
    assert second.status_code == 200
    assert second.json()["status"] == "completed"

    # 家长退回后作业重新可被孩子打卡
    reworked = parent_rework(client, item_id)
    assert reworked.status_code == 200
    assert reworked.json()["status"] == "rework"

    activate_kid(client)
    marked = kid_mark_done(client, item_id)
    assert marked.status_code == 200
    assert marked.json()["status"] == "waiting_confirm"

    login_parent(client)
    assert parent_confirm(client, item_id).json()["status"] == "completed"


def test_unmark_on_rework_and_pending_is_idempotent(client) -> None:
    login_parent(client)
    item = create_homework(client)
    item_id = item["id"]

    # pending 状态撤回：幂等 200
    pending_unmark = kid_unmark(client, item_id)
    assert pending_unmark.status_code == 200
    assert pending_unmark.json()["status"] == "pending"

    # rework 状态撤回：幂等 200，不改变状态
    assert parent_rework(client, item_id).json()["status"] == "rework"
    rework_unmark = kid_unmark(client, item_id)
    assert rework_unmark.status_code == 200
    assert rework_unmark.json()["status"] == "rework"


def test_state_machine_missing_item_returns_404(client) -> None:
    login_parent(client)
    missing = 999999

    assert kid_mark_done(client, missing).status_code == 404
    assert kid_unmark(client, missing).status_code == 404
    assert parent_confirm(client, missing).status_code == 404
    assert parent_rework(client, missing).status_code == 404

    activate_kid(client)
    assert kid_mark_done(client, missing).status_code == 404
    assert kid_unmark(client, missing).status_code == 404


# --------------------------------------------------------------------------- #
# 3. 孩子端看板：契约、四态统计、跨天口径
# --------------------------------------------------------------------------- #
def test_kid_list_contract_and_summary(client) -> None:
    login_parent(client)
    pending_item = create_homework(client, subject="语文", content="朗读课文")
    waiting_item = create_homework(client, subject="数学", content="口算 20 题")
    rework_item = create_homework(client, subject="英语", content="跟读 Unit 2")
    completed_item = create_homework(client, subject="体育", content="跳绳 100 下")
    media_id = upload_image(client, "数学.png")
    # 给其中一条挂图，顺带验证列表批量查媒体
    client.put(
        f"/api/parent/homeworks/{pending_item['id']}",
        json={
            "subject": "语文",
            "content": "朗读课文",
            "media_file_ids": [media_id],
        },
    )

    activate_kid(client)
    assert kid_mark_done(client, waiting_item["id"]).status_code == 200
    login_parent(client)
    assert parent_rework(client, rework_item["id"]).status_code == 200
    assert parent_confirm(client, completed_item["id"]).status_code == 200

    activate_kid(client)
    response = client.get("/api/kid/homeworks")
    assert response.status_code == 200, response.text
    body = response.json()

    assert set(body) == KID_LIST_FIELDS
    assert body["date"] == today_iso()
    assert set(body["summary"]) == SUMMARY_FIELDS
    assert body["summary"] == {
        "total": 4,
        "pending": 1,
        "rework": 1,
        "waiting_confirm": 1,
        "completed": 1,
    }
    assert body["latest_updated_at"] is not None
    assert body["latest_updated_at"] == max(
        item["updated_at"] for item in body["items"]
    )

    ids = [item["id"] for item in body["items"]]
    assert ids == [
        pending_item["id"],
        waiting_item["id"],
        rework_item["id"],
        completed_item["id"],
    ]
    for entry in body["items"]:
        assert set(entry) == HOMEWORK_ITEM_FIELDS

    pending_entry = next(
        item for item in body["items"] if item["id"] == pending_item["id"]
    )
    assert [media["id"] for media in pending_entry["media_files"]] == [media_id]


def test_kid_list_empty_returns_null_anchor(client) -> None:
    activate_kid(client)
    response = client.get("/api/kid/homeworks")
    assert response.status_code == 200
    assert response.json() == {
        "date": today_iso(),
        "latest_updated_at": None,
        "summary": {
            "total": 0,
            "pending": 0,
            "rework": 0,
            "waiting_confirm": 0,
            "completed": 0,
        },
        "items": [],
    }


def test_kid_list_cross_day_scope(client) -> None:
    login_parent(client)
    yesterday = shift_days(-1)

    today_daily = create_homework(client, subject="语文", content="今日朗读")
    yesterday_daily = create_homework(
        client, subject="数学", content="昨日口算", assigned_date=yesterday
    )
    completed_yesterday = create_homework(
        client, subject="英语", content="昨日跟读", assigned_date=yesterday
    )
    weekly_valid = create_homework(
        client,
        subject="科学",
        content="本周观察记录",
        homework_type="weekly",
        assigned_date=yesterday,
        due_date=shift_days(2),
    )
    weekly_completed = create_homework(
        client,
        subject="美术",
        content="本周画画",
        homework_type="weekly",
        assigned_date=yesterday,
        due_date=shift_days(2),
    )
    weekly_expired = create_homework(
        client,
        subject="音乐",
        content="上周歌曲",
        homework_type="weekly",
        assigned_date=shift_days(-5),
        due_date=yesterday,
    )

    assert parent_confirm(client, completed_yesterday["id"]).status_code == 200
    assert parent_confirm(client, weekly_completed["id"]).status_code == 200

    activate_kid(client)
    body = client.get("/api/kid/homeworks").json()
    ids = {item["id"] for item in body["items"]}

    assert today_daily["id"] in ids
    assert weekly_valid["id"] in ids
    assert yesterday_daily["id"] not in ids  # 昨日未完结日作业不进今日儿童看板
    assert completed_yesterday["id"] not in ids
    assert weekly_completed["id"] not in ids  # 已完结周作业不展示
    assert weekly_expired["id"] not in ids  # 已过期周作业不展示
    assert len(ids) == 2

    # 孩子端跨天查询只返回两类作业，且均带 14 字段结构
    for item in body["items"]:
        assert item["assigned_date"] == today_iso() or (
            item["homework_type"] == "weekly"
            and item["due_date"] >= today_iso()
            and item["status"] != "completed"
        )


# --------------------------------------------------------------------------- #
# 4. 家长端历史未结提醒
# --------------------------------------------------------------------------- #
def test_pending_history_window_and_priority(client) -> None:
    login_parent(client)
    yesterday = shift_days(-1)
    ten_days_ago = shift_days(-10)

    pending_yesterday = create_homework(
        client, subject="语文", content="昨日朗读", assigned_date=yesterday
    )
    waiting_yesterday = create_homework(
        client, subject="数学", content="昨日口算", assigned_date=yesterday
    )
    completed_yesterday = create_homework(
        client, subject="英语", content="昨日跟读", assigned_date=yesterday
    )
    weekly_yesterday = create_homework(
        client,
        subject="科学",
        content="昨日周作业",
        homework_type="weekly",
        assigned_date=yesterday,
        due_date=shift_days(2),
    )
    old_pending = create_homework(
        client, subject="其他", content="十天前作业", assigned_date=ten_days_ago
    )
    today_pending = create_homework(client, subject="美术", content="今日画画")

    assert kid_mark_done(client, waiting_yesterday["id"]).json()["status"] == (
        "waiting_confirm"
    )
    assert parent_confirm(client, completed_yesterday["id"]).status_code == 200

    default_view = client.get("/api/parent/homeworks/pending-history")
    assert default_view.status_code == 200, default_view.text
    default_body = default_view.json()
    assert default_body["days"] == 7
    ids = [item["id"] for item in default_body["items"]]

    assert ids == [waiting_yesterday["id"], pending_yesterday["id"]]
    assert completed_yesterday["id"] not in ids
    assert weekly_yesterday["id"] not in ids
    assert old_pending["id"] not in ids  # 超出 7 天窗口
    assert today_pending["id"] not in ids  # 仅历史（assigned_date < today）

    wider = client.get("/api/parent/homeworks/pending-history?days=10")
    assert wider.status_code == 200
    wider_ids = [item["id"] for item in wider.json()["items"]]
    assert wider_ids == [
        waiting_yesterday["id"],
        pending_yesterday["id"],
        old_pending["id"],
    ]

    # 每条均为 14 字段作业契约
    for entry in default_body["items"]:
        assert set(entry) == HOMEWORK_ITEM_FIELDS


def test_pending_history_rejects_invalid_days(client) -> None:
    login_parent(client)
    assert client.get("/api/parent/homeworks/pending-history?days=0").status_code == 422
    assert client.get("/api/parent/homeworks/pending-history?days=31").status_code == 422
    assert (
        client.get("/api/parent/homeworks/pending-history?days=1").status_code == 200
    )


# --------------------------------------------------------------------------- #
# 5. T1.2-QA 轻量优化回归
# --------------------------------------------------------------------------- #
def test_retry_remaps_image_indices_when_some_files_missing(
    client, db_engine, app_settings
) -> None:
    """磁盘缺失首图时，重试仍应把剩余图片正确关联到作业（下标映射方向修复）。"""
    login_parent(client)
    submission = client.post(
        "/api/parent/submissions",
        data={"raw_text": "数学：口算 20 题"},
        files=[
            ("files", ("first.png", PNG_BYTES, "image/png")),
            ("files", ("second.png", PNG_BYTES, "image/png")),
        ],
    )
    assert submission.status_code == 200, submission.text
    body = submission.json()
    assert body["submission"]["parse_status"] == "parsed"
    submission_id = body["submission"]["id"]

    with db_engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT id, storage_path FROM media_files "
                "WHERE submission_id=:sid ORDER BY id"
            ),
            {"sid": submission_id},
        ).all()
    first_media_id, first_path = rows[0].id, rows[0].storage_path
    second_media_id = rows[1].id

    # 模拟磁盘意外丢失第一张原图
    (app_settings.data_dir / "uploads" / first_path).unlink()

    retried = client.post(
        f"/api/parent/submissions/{submission_id}/retry",
        data={"raw_text": "数学：口算 30 题"},
    )
    assert retried.status_code == 200, retried.text
    retried_body = retried.json()
    assert retried_body["submission"]["parse_status"] == "parsed"

    items = retried_body["homework_items"]
    assert len(items) == 1
    linked_ids = [media["id"] for media in items[0]["media_files"]]
    assert linked_ids == [second_media_id]
    assert first_media_id not in linked_ids
