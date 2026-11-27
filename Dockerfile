# Dockerfile —— 后端 + 已构建前端（单镜像，静态文件由 FastAPI 提供）
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    IW_HOST=0.0.0.0 \
    IW_PORT=8077 \
    IW_DATA_DIR=/data \
    IW_DB_PATH=/data/workbench.db

# --- 前端构建
FROM node:22-slim AS frontend
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm install --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# --- 运行时
FROM base
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends \
      libxml2 libxslt1.1 ca-certificates && rm -rf /var/lib/apt/lists/*
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install -r /app/backend/requirements.txt
COPY backend/ /app/backend/
COPY scripts/ /app/scripts/
COPY config/ /app/config/
COPY data/imports/ /app/data/imports/
COPY --from=frontend /app/frontend/dist /app/frontend/dist

# Phase 1 信源库导入（幂等；容器每次启动都会执行一次）
COPY docker-entrypoint.sh /app/docker-entrypoint.sh
RUN chmod +x /app/docker-entrypoint.sh

VOLUME ["/data"]
EXPOSE 8077
# 注意：容器内监听 0.0.0.0 仅供 docker-compose 端口映射使用；
# 默认映射到宿主机 127.0.0.1，不会暴露到公网。
ENTRYPOINT ["/app/docker-entrypoint.sh"]
