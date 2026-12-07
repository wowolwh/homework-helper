# syntax=docker/dockerfile:1
# =============================================================================
# 作业小助手 · 多阶段生产镜像
# 构建上下文固定为 src/（见 deploy/docker-compose.yml 的 context: ..）
#   docker compose -f deploy/docker-compose.yml build
# =============================================================================

# ---------------------------- Stage 1: 前端构建 ----------------------------
FROM node:22-alpine AS frontend-builder

WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---------------------------- Stage 2: 运行时 ------------------------------
FROM python:3.12-slim AS runtime

ENV TZ=Asia/Shanghai \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DATA_DIR=/data \
    STATIC_DIR=/app/static

# ffmpeg：录音标准化转码（16kHz 单声道 WAV）
# sqlite3：运维手册中的 WAL 在线安全备份
# gosu：入口脚本先修 /data 属主再降权运行，bind mount 场景零手动 chown
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg tzdata sqlite3 gosu \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# 只安装生产依赖（不安装 pytest 等 dev 依赖，控制镜像体积与内存）
COPY backend/pyproject.toml /app/pyproject.toml
COPY backend/app /app/app
RUN pip install --no-cache-dir .

# 前端构建产物落到 FastAPI 的 STATIC_DIR
COPY --from=frontend-builder /frontend/dist /app/static

# 非 root 运行：创建 appuser，并写入入口脚本
# 容器以 root 启动 → 修正 bind mount 的 /data 属主 → gosu 降权为 appuser
RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin appuser \
    && mkdir -p /data /app/static \
    && chown -R appuser:appuser /app /data \
    && printf '%s\n' \
        '#!/bin/sh' \
        'set -e' \
        'if [ "$(id -u)" = "0" ]; then' \
        '    mkdir -p /data' \
        '    chown -R appuser:appuser /data' \
        '    exec gosu appuser "$@"' \
        'fi' \
        'exec "$@"' \
        > /usr/local/bin/entrypoint.sh \
    && chmod +x /usr/local/bin/entrypoint.sh

EXPOSE 8000

# 健康检查复用 Python 标准库，避免额外安装 curl
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3).read()"]

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
# 单 worker：SQLite 单写者 + 严控 2G 云主机内存；信任 Caddy 的转发头
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--proxy-headers", "--forwarded-allow-ips=*"]
