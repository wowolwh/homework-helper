"""T4.1 研发自检：SPA 静态托管隔离、生产弱密钥告警与部署配置完整性。

运行方式（在 src/backend/ 下）：
    pytest -v tests/test_foundation_and_auth.py tests/test_parent_homework_api.py \
        tests/test_kid_and_confirm_api.py tests/test_voice_api.py \
        tests/test_static_and_deploy.py

覆盖 docs/Spec/T4.1-docker-caddy-deploy.md 第四节验收标准：
1. `static_dir` 注入时 `/`、`/parent`、`/kid` 回退 index.html（no-cache），
   `/assets/*` 与根级静态文件可直接读取，`/api/*` 严格 404 JSON，路径穿越不泄露文件；
2. 未配置 `static_dir` 的本地开发模式不受影响；
3. `APP_ENV=production` + 模板默认密钥会输出 WARNING；
4. Dockerfile / docker-compose.yml / Caddyfile / .dockerignore / 运维手册 / .env.example
   的结构化与关键指令校验。
"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
import yaml
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.config import SRC_DIR, Settings
from app.main import _resolve_inside_static_root, create_app

PARENT_PASSWORD = "t41-parent-pass"
KID_ACCESS_TOKEN = "t41-kid-token"
COOKIE_SECRET = "t41-cookie-secret-0123456789abcdef"

TEST_FILE = Path(__file__).resolve()
BACKEND_ROOT = TEST_FILE.parents[1]
SRC_ROOT = TEST_FILE.parents[2]
REPO_ROOT = TEST_FILE.parents[3]

DEPLOY_DIR = SRC_ROOT / "deploy"
DOCKERFILE = DEPLOY_DIR / "Dockerfile"
COMPOSE_FILE = DEPLOY_DIR / "docker-compose.yml"
CADDYFILE = DEPLOY_DIR / "Caddyfile"
DOCKERIGNORE = SRC_ROOT / ".dockerignore"
ENV_EXAMPLE = SRC_ROOT / ".env.example"
MANUAL = REPO_ROOT / "docs" / "部署与运维手册.md"

INDEX_HTML = "<!doctype html><html><body><div id='app'>作业小助手 SPA</div></body></html>"
APP_JS = "console.log('homework-helper');"


# --------------------------------------------------------------------------- #
# 夹具
# --------------------------------------------------------------------------- #
@pytest.fixture()
def static_dir(tmp_path: Path) -> Path:
    root = tmp_path / "static"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text(INDEX_HTML, encoding="utf-8")
    (root / "assets" / "app.js").write_text(APP_JS, encoding="utf-8")
    (root / "favicon.ico").write_bytes(b"\x00\x00\x01\x00favicon")
    (root / "robots.txt").write_text("User-agent: *\n", encoding="utf-8")
    return root


def build_settings(tmp_path: Path, static_dir: Path | None, **overrides) -> Settings:
    payload = {
        "app_env": "test",
        "data_dir": tmp_path / "data",
        "static_dir": static_dir,
        "cookie_secret": COOKIE_SECRET,
        "cookie_secure": False,
        "parent_password": PARENT_PASSWORD,
        "kid_access_token": KID_ACCESS_TOKEN,
        "ai_provider": "mock",
        "ai_api_key": "",
    }
    payload.update(overrides)
    return Settings(**payload)


@pytest.fixture()
def spa_client(tmp_path: Path, static_dir: Path):
    app = create_app(build_settings(tmp_path, static_dir))
    with TestClient(app) as client:
        yield client, static_dir


# --------------------------------------------------------------------------- #
# 1. SPA 历史路由回退与缓存头
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "path", ["/", "/parent", "/kid", "/parent/login", "/parent/homeworks/12"]
)
def test_spa_routes_fall_back_to_index_with_no_cache(spa_client, path) -> None:
    client, _static = spa_client
    response = client.get(path)
    assert response.status_code == 200, response.text
    assert "作业小助手 SPA" in response.text
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["content-type"].startswith("text/html")


def test_static_assets_and_root_files_are_served(spa_client) -> None:
    client, _static = spa_client

    asset = client.get("/assets/app.js")
    assert asset.status_code == 200
    assert asset.text == APP_JS
    assert "javascript" in asset.headers["content-type"]

    favicon = client.get("/favicon.ico")
    assert favicon.status_code == 200
    assert favicon.content.startswith(b"\x00\x00\x01\x00")

    robots = client.get("/robots.txt")
    assert robots.status_code == 200
    assert robots.text.startswith("User-agent")


# --------------------------------------------------------------------------- #
# 2. /api/* 隔离与路径穿越防护
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("path", ["/api", "/api/nonexistent", "/api/parent/unknown"])
def test_api_paths_never_fall_back_to_index(spa_client, path) -> None:
    client, _static = spa_client
    response = client.get(path)
    assert response.status_code == 404
    assert response.json() == {"detail": "接口不存在"}
    assert "作业小助手 SPA" not in response.text


def test_existing_api_and_docs_routes_still_work(spa_client) -> None:
    client, _static = spa_client
    assert client.get("/api/health").status_code == 200
    assert client.get("/openapi.json").status_code == 200


def test_path_traversal_never_reads_outside_static_root(
    spa_client, tmp_path: Path
) -> None:
    client, static_dir = spa_client
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP-SECRET-CONTENT", encoding="utf-8")

    for raw_path in (
        "/..%2Fsecret.txt",
        "/%2E%2E%2Fsecret.txt",
        "/assets/..%2F..%2Fsecret.txt",
    ):
        response = client.get(raw_path)
        assert "TOP-SECRET-CONTENT" not in response.text, raw_path

    # 直接校验解析函数：任何越界路径都必须 404
    root = static_dir.resolve()
    with pytest.raises(HTTPException):
        _resolve_inside_static_root(root, "../secret.txt")
    with pytest.raises(HTTPException):
        _resolve_inside_static_root(root, "assets/../../secret.txt")
    with pytest.raises(HTTPException):
        _resolve_inside_static_root(root, "..\\secret.txt")

    resolved = _resolve_inside_static_root(root, "assets/app.js")
    assert resolved == (root / "assets" / "app.js").resolve()
    assert resolved.is_file()


# --------------------------------------------------------------------------- #
# 3. 本地开发模式与缺失入口
# --------------------------------------------------------------------------- #
def test_local_mode_without_static_dir_keeps_api_only(tmp_path: Path) -> None:
    missing = tmp_path / "missing-static"
    app = create_app(build_settings(tmp_path, missing))
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        assert client.get("/").status_code == 404
        assert client.get("/parent").status_code == 404


def test_static_dir_without_index_is_ignored(tmp_path: Path) -> None:
    root = tmp_path / "static-no-index"
    (root / "assets").mkdir(parents=True)
    (root / "assets" / "app.js").write_text(APP_JS, encoding="utf-8")

    app = create_app(build_settings(tmp_path, root))
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        assert client.get("/").status_code == 404


# --------------------------------------------------------------------------- #
# 4. 生产环境默认弱密钥告警
# --------------------------------------------------------------------------- #
def test_production_default_secrets_trigger_warning(tmp_path: Path, caplog) -> None:
    settings = build_settings(
        tmp_path,
        tmp_path / "missing-static",
        app_env="production",
        cookie_secret="change-me-to-random-32-chars",
        parent_password="123456",
        kid_access_token="change-me-kid-token",
    )
    app = create_app(settings)
    with caplog.at_level(logging.WARNING, logger="app.main"):
        with TestClient(app):
            pass

    warnings = [
        record.getMessage()
        for record in caplog.records
        if record.levelno == logging.WARNING
    ]
    joined = "\n".join(warnings)
    assert "模板默认密钥" in joined
    assert "COOKIE_SECRET" in joined
    assert "PARENT_PASSWORD" in joined
    assert "KID_ACCESS_TOKEN" in joined


def test_production_strong_secrets_do_not_warn(tmp_path: Path, caplog) -> None:
    settings = build_settings(
        tmp_path,
        tmp_path / "missing-static",
        app_env="production",
        cookie_secret="f" * 64,
        parent_password="a-strong-parent-pass",
        kid_access_token="a-strong-kid-token",
    )
    app = create_app(settings)
    with caplog.at_level(logging.WARNING, logger="app.main"):
        with TestClient(app):
            pass

    joined = "\n".join(record.getMessage() for record in caplog.records)
    assert "模板默认密钥" not in joined


def test_development_default_secrets_do_not_warn(tmp_path: Path, caplog) -> None:
    settings = build_settings(tmp_path, tmp_path / "missing-static", app_env="test")
    app = create_app(settings)
    with caplog.at_level(logging.WARNING, logger="app.main"):
        with TestClient(app):
            pass

    joined = "\n".join(record.getMessage() for record in caplog.records)
    assert "模板默认密钥" not in joined


# --------------------------------------------------------------------------- #
# 5. config.py 的 static_dir 解析口径
# --------------------------------------------------------------------------- #
def test_relative_static_dir_is_resolved_against_src(tmp_path: Path) -> None:
    settings = Settings(app_env="test", static_dir="static-relative-test")
    assert settings.static_dir == (SRC_DIR / "static-relative-test").resolve()


def test_absolute_static_dir_is_kept(tmp_path: Path) -> None:
    target = tmp_path / "abs-static"
    settings = Settings(app_env="test", static_dir=target)
    assert settings.static_dir == target


def test_blank_static_dir_is_treated_as_unset(tmp_path: Path) -> None:
    settings = Settings(app_env="test", static_dir="   ")
    # 留空即“未设置”：本机无 /app/static 时为 None（容器内才会自动探测到）
    assert settings.static_dir is None or settings.static_dir.is_dir()


# --------------------------------------------------------------------------- #
# 6. 部署配置结构化校验
# --------------------------------------------------------------------------- #
def test_deploy_files_exist() -> None:
    for path in (
        DOCKERFILE,
        COMPOSE_FILE,
        CADDYFILE,
        DOCKERIGNORE,
        ENV_EXAMPLE,
        MANUAL,
    ):
        assert path.is_file(), f"缺少部署交付文件: {path}"


def test_dockerfile_is_multistage_with_ffmpeg_and_healthcheck() -> None:
    content = DOCKERFILE.read_text(encoding="utf-8")
    assert "node:22-alpine" in content
    assert "python:3.12-slim" in content
    assert "AS frontend-builder" in content
    assert "AS runtime" in content
    assert "npm ci" in content
    assert "npm run build" in content
    assert "COPY --from=frontend-builder /frontend/dist /app/static" in content
    assert "ffmpeg" in content
    assert "tzdata" in content
    assert "HEALTHCHECK" in content
    assert "/api/health" in content
    assert "EXPOSE 8000" in content
    assert "uvicorn" in content
    assert '"--workers", "1"' in content
    assert "--proxy-headers" in content
    assert "DATA_DIR=/data" in content
    assert "STATIC_DIR=/app/static" in content
    assert "useradd" in content and "appuser" in content


def test_compose_structure_and_memory_limits() -> None:
    compose = yaml.safe_load(COMPOSE_FILE.read_text(encoding="utf-8"))
    services = compose["services"]
    assert {"app", "caddy"} <= set(services)

    app = services["app"]
    assert app["build"]["context"] == ".."
    assert app["build"]["dockerfile"] == "deploy/Dockerfile"
    assert app["env_file"] == ["../.env"]
    assert app["environment"]["DATA_DIR"] == "/data"
    assert app["environment"]["STATIC_DIR"] == "/app/static"
    assert any(volume.endswith(":/data") for volume in app["volumes"])
    assert app["restart"] == "unless-stopped"
    assert app["mem_limit"] == "512m"

    healthcheck = app["healthcheck"]
    assert healthcheck["test"][0] == "CMD"
    assert any("/api/health" in str(part) for part in healthcheck["test"])
    assert healthcheck["retries"] >= 3
    assert healthcheck["start_period"]

    caddy = services["caddy"]
    assert caddy["image"] == "caddy:2-alpine"
    assert caddy["env_file"] == ["../.env"]
    assert "environment" not in caddy or "APP_DOMAIN" not in caddy.get(
        "environment", {}
    )
    assert {"80:80", "443:443", "443:443/udp"} <= set(caddy["ports"])
    assert "./Caddyfile:/etc/caddy/Caddyfile:ro" in caddy["volumes"]
    assert "caddy_data:/data" in caddy["volumes"]
    assert "caddy_config:/config" in caddy["volumes"]
    assert caddy["depends_on"]["app"]["condition"] == "service_healthy"
    assert caddy["restart"] == "unless-stopped"
    assert caddy["mem_limit"] == "128m"

    assert "caddy_data" in compose["volumes"]
    assert "caddy_config" in compose["volumes"]


def test_compose_caddy_reads_src_env_without_app_domain_override() -> None:
    """P0 回归（T4.1-QA）：caddy 必须读取 src/.env，不得用 ${APP_DOMAIN:-:80} 覆盖。"""
    raw = COMPOSE_FILE.read_text(encoding="utf-8")
    compose = yaml.safe_load(raw)
    caddy = compose["services"]["caddy"]

    assert caddy["env_file"] == ["../.env"], "caddy 服务必须挂载 env_file: ../.env"
    assert "environment" not in caddy, "caddy 不应再用 environment 覆盖 APP_DOMAIN"
    assert "${APP_DOMAIN" not in raw, "compose 文件不得再插值 APP_DOMAIN"
    assert "APP_DOMAIN:-:80" not in raw, "不得保留 ${APP_DOMAIN:-:80} 空默认覆盖"
    # APP_DOMAIN 由容器环境变量注入，Caddyfile 自带留空回退 :80
    assert "{$APP_DOMAIN::80}" in CADDYFILE.read_text(encoding="utf-8")


def test_caddyfile_has_auto_https_body_limit_compression_and_proxy() -> None:
    content = CADDYFILE.read_text(encoding="utf-8")
    assert "{$APP_DOMAIN::80}" in content
    assert "encode zstd gzip" in content
    assert "max_size 30MB" in content
    assert "reverse_proxy app:8000" in content
    assert "X-Forwarded-Proto" in content
    assert "X-Forwarded-For" in content


def test_dockerignore_excludes_secrets_data_and_build_artifacts() -> None:
    lines = {
        line.strip()
        for line in DOCKERIGNORE.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    required = {
        ".env",
        ".env.*",
        "!.env.example",
        "data/",
        "backend/.venv/",
        "backend/.pytest_cache/",
        "backend/tests/",
        "frontend/node_modules/",
        "frontend/dist/",
        "**/__pycache__/",
        "*.pyc",
    }
    missing = required - lines
    assert not missing, f".dockerignore 缺少排除项: {sorted(missing)}"


def test_env_example_declares_deploy_keys_without_real_secrets() -> None:
    content = ENV_EXAMPLE.read_text(encoding="utf-8")
    for key in (
        "APP_DOMAIN=",
        "STATIC_DIR=",
        "HOST_DATA_DIR=",
        "AI_API_KEY=",
        "APP_ENV=production",
        "COOKIE_SECURE=true",
        "AI_PROVIDER=dashscope",
    ):
        assert key in content, f".env.example 缺少: {key}"

    api_key_line = next(
        line.strip()
        for line in content.splitlines()
        if line.strip().startswith("AI_API_KEY=")
    )
    assert api_key_line == "AI_API_KEY="  # 模板中不得出现任何真实 Key


def test_manual_covers_deploy_ai_backup_and_kid_acceptance() -> None:
    content = MANUAL.read_text(encoding="utf-8")
    for keyword in (
        "docker compose up -d --build",
        "APP_DOMAIN",
        "API_KEY",
        "dashscope",
        "docker stats",
        "/data",
        "sqlite3",
        ".backup",
        "WAL",
        "恢复",
        "希沃",
        "ffmpeg",
        "HTTPS",
        "配对",
        "麦克风",
    ):
        assert keyword in content, f"运维手册缺少关键内容: {keyword}"


def test_repository_never_commits_real_env_file() -> None:
    assert not (SRC_ROOT / ".env").exists(), "仓库内不得存在真实 src/.env"
    gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert ".env" in gitignore
