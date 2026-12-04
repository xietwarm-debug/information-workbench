"""system.py —— 健康检查 / 设置 / 统计 / 备份"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter
from sqlalchemy import func, select

from ..config import settings
from ..db import raw_connect, session_scope
from ..models import Article, Channel, Endpoint, Publisher, Subscription
from ..services.settings_service import ai_runtime_config, get_all, set_many, validate_connection
from .common import ApiError

router = APIRouter(tags=["system"])


def _is_within_dir(child: Path, parent: Path) -> bool:
    c = os.path.normcase(os.path.normpath(str(child)))
    p = os.path.normcase(os.path.normpath(str(parent)))
    return c.startswith(p.rstrip("\\/") + os.sep)


@router.get("/health")
def health(full: bool = False):
    db_path = Path(settings.db_path)
    size_bytes = db_path.stat().st_size if db_path.exists() else 0
    con = raw_connect()
    try:
        con.execute("SELECT 1").fetchone()
        fts = con.execute("SELECT COUNT(*) FROM articles_fts").fetchone()[0]
        c_row = con.execute(
            "SELECT "
            "(SELECT COUNT(*) FROM publisher), "
            "(SELECT COUNT(*) FROM channel), "
            "(SELECT COUNT(*) FROM endpoint), "
            "(SELECT COUNT(*) FROM subscriptions), "
            "(SELECT COUNT(*) FROM articles)"
        ).fetchone()
        counts = {
            "publishers": int(c_row[0] or 0),
            "channels": int(c_row[1] or 0),
            "endpoints": int(c_row[2] or 0),
            "subscriptions": int(c_row[3] or 0),
            "articles": int(c_row[4] or 0),
        }
        integrity = con.execute("PRAGMA quick_check").fetchone()[0] if full else "ok"
    finally:
        con.close()
    cfg = ai_runtime_config()
    return {
        "status": "ok" if integrity == "ok" else "degraded",
        "version": settings.version,
        "time": datetime.now(timezone.utc).isoformat(),
        "db": {
            "path": str(db_path),
            "size_bytes": size_bytes,
            "integrity": integrity,
            "fts_rows": fts,
        },
        "counts": counts,
        "ai": {"configured": cfg["configured"], "enabled": cfg["enabled"]},
        "scheduler": scheduler_state(),
    }


def scheduler_state() -> dict:
    from ..scheduler.runner import get_state
    return get_state()


@router.get("/settings")
def read_settings():
    allv = get_all()
    cfg = ai_runtime_config()
    # 绝不返回密钥本身
    return {
        "settings": allv,
        "ai": {k: v for k, v in cfg.items() if k not in ("api_key",)},
        "env": {"host": settings.host, "port": settings.port,
                "db_path": str(settings.db_path),
                "obsidian_dir": settings.obsidian_dir,
                "ai_base_url": settings.ai_base_url,
                "ai_key_present": bool(settings.ai_api_key)},
    }


@router.put("/settings")
def write_settings(payload: dict):
    allowed = {"scoring_weights", "collection", "ui", "export", "ai"}
    clean = {k: v for k, v in (payload or {}).items() if k in allowed}
    if not clean:
        raise ApiError(400, "NOTHING_TO_UPDATE", "没有可更新的设置项（允许：%s）"
                       % ", ".join(sorted(allowed)))
    if "scoring_weights" in clean:
        w = clean["scoring_weights"]
        total = sum(float(v) for v in w.values() if isinstance(v, (int, float)))
        if total <= 0:
            raise ApiError(422, "INVALID_WEIGHTS", "评分权重之和必须大于 0")
        clean["scoring_weights"] = {k: float(v) for k, v in w.items()}
    if "ai" in clean:
        ai = clean["ai"]
        if not isinstance(ai, dict) or any(k in ai for k in ("api_key", "token", "headers", "password")):
            raise ApiError(422, "INVALID_AI_SETTINGS", "服务密钥请保存在服务端环境变量中")
        if "connection" in ai:
            try:
                ai["connection"] = validate_connection(ai["connection"])
            except ValueError as exc:
                raise ApiError(422, "INVALID_MODEL_CONNECTION", str(exc)) from exc
    out = set_many(clean)
    return {"updated": list(clean.keys()), "settings": out}


@router.get("/stats")
def stats():
    with session_scope() as s:
        by_domain = s.execute(select(Publisher.domain, func.count())
                              .group_by(Publisher.domain).order_by(func.count().desc())).all()
        by_region = s.execute(select(Publisher.region, func.count())
                              .group_by(Publisher.region).order_by(func.count().desc())).all()
        by_tier = s.execute(select(Channel.tier, func.count()).group_by(Channel.tier)).all()
        arts_dom = s.execute(select(Article.primary_domain, func.count())
                             .group_by(Article.primary_domain)
                             .order_by(func.count().desc())).all()
        arts_tier = s.execute(select(Article.source_tier, func.count())
                              .group_by(Article.source_tier)).all()
        import_report = None
        p = settings.data_dir / "import_report.json"
        if p.exists():
            import_report = json.loads(p.read_text(encoding="utf-8"))
    return {"publishers_by_domain": [{"domain": d, "count": c} for d, c in by_domain if d],
            "publishers_by_region": [{"region": d, "count": c} for d, c in by_region if d],
            "channels_by_tier": [{"tier": d, "count": c} for d, c in by_tier if d],
            "articles_by_domain": [{"domain": d or "未分类", "count": c} for d, c in arts_dom],
            "articles_by_tier": [{"tier": d or "未分类", "count": c} for d, c in arts_tier],
            "import_report": import_report}


@router.post("/backup")
def backup(target: str | None = None):
    """在线备份（使用 SQLite backup API，安全处理 WAL；仅允许写入 data_dir/backups 下）"""
    backup_dir = (Path(settings.data_dir) / "backups").resolve()
    backup_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    if target is not None and str(target).strip() != "":
        raw = str(target).strip()
        if "\x00" in raw or ".." in raw.replace("\\", "/").split("/"):
            raise ApiError(400, "INVALID_BACKUP_PATH", "备份目标路径不允许包含 '..' 路径穿越")
        tp = Path(raw)
        out = tp.resolve() if tp.is_absolute() else (backup_dir / tp).resolve()
        if not _is_within_dir(out, backup_dir):
            raise ApiError(400, "INVALID_BACKUP_PATH",
                           "备份目标必须位于默认备份目录内：%s" % backup_dir)
        if out.suffix.lower() not in (".db", ".sqlite", ".sqlite3"):
            raise ApiError(400, "INVALID_BACKUP_PATH",
                           "备份文件后缀必须为 .db / .sqlite / .sqlite3")
    else:
        out = (backup_dir / ("workbench_%s.db" % ts)).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(str(settings.db_path))
    dst = sqlite3.connect(str(out))
    try:
        with dst:
            src.backup(dst)
    finally:
        src.close()
        dst.close()
    return {"backup": str(out), "size_bytes": out.stat().st_size,
            "created_at": datetime.now(timezone.utc).isoformat()}


@router.get("/backups")
def list_backups():
    d = settings.data_dir / "backups"
    if not d.exists():
        return {"items": []}
    items = [{"file": str(p), "size_bytes": p.stat().st_size,
              "mtime": datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).isoformat()}
             for p in sorted(d.glob("*.db"), reverse=True)]
    return {"items": items[:50]}


@router.post("/restore")
def restore(payload: dict):
    """从备份文件恢复（会先做一次安全备份；只接受结构合法的 SQLite）"""
    """
    恢复备份：先做一次当前库的安全备份，再复制回去。
    必须在调度器停止时执行（接口会先暂停调度器）。
    """
    src = (payload or {}).get("file")
    if not src:
        raise ApiError(400, "BACKUP_NOT_FOUND", "必须提供备份文件路径（file）")
    sp = Path(src).resolve()
    if sp.suffix.lower() not in (".db", ".sqlite", ".sqlite3"):
        raise ApiError(400, "INVALID_BACKUP", "只接受 .db/.sqlite/.sqlite3 备份文件")
    if not sp.is_file():
        raise ApiError(400, "BACKUP_NOT_FOUND", "备份文件不存在：%s" % sp)
    # 只允许恢复本系统的备份目录或用户显式传入的、结构合法的 SQLite 文件
    backup_dir = (settings.data_dir / "backups").resolve()
    in_backup_dir = backup_dir in sp.parents
    with sqlite3.connect(str(sp)) as probe:
        try:
            tables = {r[0] for r in probe.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
        except sqlite3.DatabaseError as e:
            raise ApiError(400, "INVALID_BACKUP", "文件不是有效的 SQLite 数据库：%s" % e)
    if "publisher" not in tables or "articles" not in tables:
        raise ApiError(400, "INVALID_BACKUP", "该文件不是本系统的数据库（缺少核心表）")
    if not in_backup_dir and not (payload or {}).get("allow_outside_backup_dir"):
        raise ApiError(400, "CONFIRM_REQUIRED",
                       "备份文件不在默认备份目录内；如需恢复请显式传 "
                       "allow_outside_backup_dir=true",
                       {"file": str(sp), "backup_dir": str(backup_dir)})
    from ..scheduler.runner import pause, resume
    pause()
    try:
        safety = backup()
        for suffix in ("-wal", "-shm"):
            p = Path(str(settings.db_path) + suffix)
            if p.exists():
                p.unlink()
        shutil.copy2(src, settings.db_path)
    finally:
        resume()
    return {"restored_from": src, "safety_backup": safety["backup"]}
