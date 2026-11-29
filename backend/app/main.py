"""
main.py —— FastAPI 应用入口

启动方式（Windows 本地）：
    cd backend
    python -m uvicorn app.main:app --host 127.0.0.1 --port 8077

生产/日常使用建议用仓库根的 scripts/start.ps1（会先建库、导入、再启动）。
"""
from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .api import (articles, events as events_api, homepage, registry as registry_api,
                  registry_health as registry_health_api,
                  research as research_api,
                  signals as signals_api, sources, system, workspace)
from .config import settings

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("iw")

app = FastAPI(
    title="Information Workbench API",
    version=settings.version,
    description=("个人全球信息工作台 API。数据分两层：Phase 1 信源库（机构/渠道/入口）"
                 "与本系统运行时数据（订阅/文章/AI 分析/简报/笔记）。"),
    docs_url="/api/docs", redoc_url="/api/redoc", openapi_url="/api/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173",
                   "http://localhost:8077", "http://127.0.0.1:8077"],
    allow_credentials=False, allow_methods=["*"], allow_headers=["*"],
)


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):  # noqa: ANN001
    log.exception("unhandled error on %s", request.url.path)
    return JSONResponse(status_code=500,
                        content={"error": {"code": "INTERNAL_ERROR",
                                           "message": str(exc)[:300],
                                           "detail": {"path": request.url.path}}})


# 本机单用户服务没有账号体系，但"无鉴权 + 可让服务器出网并落库"的写接口会被浏览器里的
# 任意页面利用（CSRF）：实测 `Origin: evil` + `Content-Type: text/plain` 的
# `POST /api/v1/registry/import/dry-run` 可以绕过 CORS 预检并写入一行。
# 这里对**所有非 GET 的 /api/v1 请求**做来源校验：带了 Origin 且不在白名单就拒绝。
ALLOWED_ORIGINS = {"http://localhost:5173", "http://127.0.0.1:5173",
                   "http://localhost:8077", "http://127.0.0.1:8077",
                   "http://localhost:8099", "http://127.0.0.1:8099"}


@app.middleware("http")
async def _origin_guard(request: Request, call_next):  # noqa: ANN001
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("origin")
        if origin and origin not in ALLOWED_ORIGINS:
            return JSONResponse(status_code=403,
                                content={"error": {"code": "ORIGIN_NOT_ALLOWED",
                                                   "message": "跨站来源被拒绝（CSRF 防护）",
                                                   "detail": {"origin": origin}}})
    return await call_next(request)


for r in (homepage.router, articles.router, sources.router, workspace.router,
          events_api.router, research_api.router, signals_api.router, system.router,
          registry_api.router, registry_health_api.router):
    app.include_router(r, prefix="/api/v1")

# 别名：任务书里写的 /api/v1/dashboard 等已在 articles.router 中提供
@app.get("/api/v1")
def api_root():
    return {"name": "Information Workbench", "version": settings.version,
            "docs": "/api/docs", "endpoints": [
                "/api/v1/home", "/api/v1/quality/distribution",
                "/api/v1/dashboard", "/api/v1/articles", "/api/v1/articles/{id}",
                "/api/v1/search", "/api/v1/publishers", "/api/v1/channels",
                "/api/v1/endpoints", "/api/v1/subscriptions", "/api/v1/topics",
                "/api/v1/events", "/api/v1/research/overview", "/api/v1/signals",
                "/api/v1/briefs", "/api/v1/collections", "/api/v1/jobs",
                "/api/v1/health", "/api/v1/settings", "/api/v1/exports/articles"]}


@app.on_event("startup")
def _startup() -> None:
    from .internal.schema import create_all, ensure_defaults
    create_all()
    ensure_defaults()
    from .scheduler.runner import start as start_scheduler
    st = start_scheduler()
    log.info("scheduler: %s", st.get("running"))


@app.on_event("shutdown")
def _shutdown() -> None:
    from .scheduler.runner import stop as stop_scheduler
    stop_scheduler()


# ---------------- 前端静态文件（构建后由后端一并提供，避免跨域与端口问题）
DIST = Path(settings.frontend_dist)
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=str(DIST / "assets")), name="assets")

    @app.get("/{full_path:path}")
    def spa(full_path: str):
        if full_path.startswith("api/"):
            return JSONResponse(status_code=404, content={"error": {"code": "NOT_FOUND",
                                                                   "message": full_path}})
        candidate = DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(DIST / "index.html")
else:
    @app.get("/")
    def root_no_frontend():
        return {"message": "前端尚未构建。开发模式请运行 frontend: npm run dev；"
                           "或先执行 npm run build 生成 frontend/dist。",
                "api": "/api/v1", "docs": "/api/docs"}
