"""
corpus_lib.py — Stage D 语料构建共用库（复用 se_v06，不重写采集逻辑）。

设计约束（来自 Stage D 任务书）：
  * 全部网络访问走 se_v06.fetch.HttpClient：SSRF 防护 + 单主机 ≥2s 间隔 + 重试 + 体积上限；
  * 抓取前必须先过 se_v06.safety.check_robots；robots.txt 探测同样受 2s 限速约束，并按主机缓存；
  * snapshot 保存的是"服务端原样返回的字节"，不做任何改写；
  * 每条记录都带 sha256 / bytes / http status / fetched_at(UTC) / 可复现命令。
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import sys as _sys

# 优先从"冻结副本"导入（见 pin_toolkit.py 的说明：src/se_v06/ 期间被并行实验改写）
_PIN = Path(r"E:\Work\search\information-workbench\research\v0.6\source_engineering\experiments\stage_d\_pinned_toolkit")
if _PIN.exists():
    _sys.path.insert(0, str(_PIN))

from se_v06.detect import decode_bytes, sniff_format  # noqa: E402
from se_v06.fetch import HttpClient  # noqa: E402
from se_v06.safety import check_robots  # noqa: E402

ROOT = Path(r"E:\Work\search\information-workbench\research\v0.6\source_engineering")
CORPUS = ROOT / "corpus"
SNAP = CORPUS / "snapshots"
GOLD = CORPUS / "gold"
RECORDS = ROOT / "records"
EXPDIR = ROOT / "experiments" / "stage_d"
NOTES = ROOT / "_notes"

for d in (CORPUS, SNAP, GOLD, RECORDS, EXPDIR):
    d.mkdir(parents=True, exist_ok=True)

PYEXE = r"E:\Work\search\_work\venvs\v06\Scripts\python.exe"
SRC = str(ROOT / "src")

# 单例客户端：min_interval=2.0 (>=2s per host)，全局串行抓取（本实验不开并发）
CLIENT = HttpClient(min_interval=2.0, retries=2, max_bytes=8 * 1024 * 1024)

ROBOTS_CACHE_PATH = CORPUS / "robots_cache.json"


def _load_robots_cache() -> dict:
    try:
        return json.loads(ROBOTS_CACHE_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


_ROBOTS_CACHE = _load_robots_cache()


def _save_robots_cache() -> None:
    try:
        ROBOTS_CACHE_PATH.write_text(
            json.dumps(_ROBOTS_CACHE, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def _rate_limited_robots_get(url: str, timeout: float = 10.0):
    """给 check_robots 用的 http_get：先过与正文抓取同一套限速器，避免对 robots.txt 搞特权请求。"""
    host = urlsplit(url).hostname or ""
    CLIENT.limiter.wait(host)
    return CLIENT.get_text_probe(url, timeout=timeout)


def robots_verdict(url: str, *, persist: bool = True) -> dict:
    """按 origin 缓存 robots 判定，返回可写入 manifest 的 dict。"""
    origin = "%s://%s" % (urlsplit(url).scheme, urlsplit(url).netloc)
    if origin in _ROBOTS_CACHE:
        return _ROBOTS_CACHE[origin]
    v = check_robots(url, CLIENT.ua, _rate_limited_robots_get)
    rec = {
        "robots_url": v.robots_url,
        "status": v.status,
        "robots_status_code": v.robots_status_code,
        "crawl_delay": v.crawl_delay,
        "note": v.note,
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    _ROBOTS_CACHE[origin] = rec
    if persist:
        _save_robots_cache()
    return rec


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


SLUG_RE = re.compile(r"[^a-zA-Z0-9_.-]+")


def safe_id(doc_id: str) -> str:
    return SLUG_RE.sub("-", doc_id).strip("-")


def fetch_document(doc: dict, *, dry: bool = False) -> dict:
    """
    doc: {"id", "url", "stratum", "language", "page_type", "note"?, "accept"?}
    返回 manifest 条目（含 snapshot 路径、sha256、robots 判定、可复现命令）。
    """
    url = doc["url"]
    doc_id = safe_id(doc["id"])
    robots = robots_verdict(url)
    rec: dict = {
        "id": doc_id,
        "url": url,
        "stratum": doc.get("stratum"),
        "language": doc.get("language"),
        "page_type": doc.get("page_type"),
        "note": doc.get("note"),
        "robots": robots,
        "fetched_at": None,
        "http_status": None,
        "content_type": None,
        "bytes": 0,
        "sha256": None,
        "snapshot": None,
        "format": None,
        "encoding": None,
        "final_url": None,
        "truncated": False,
        "error": None,
        "fetch_command": (
            'powershell -NoProfile -Command "cd E:\\Work\\search\\information-workbench; '
            '$env:PYTHONPATH=\'%s\'; & \'%s\' -X utf8 experiments\\stage_d\\build_corpus.py --ids %s"'
            % (SRC, PYEXE, doc_id)
        ),
        "fetch_impl": "se_v06.fetch.HttpClient(min_interval=2.0) + se_v06.safety.check_robots",
    }
    if robots["status"] == "disallowed":
        rec["error"] = "ROBOTS_DISALLOWED"
        return rec
    if dry:
        return rec

    out = CLIENT.get(url, accept=doc.get("accept"))
    rec["fetched_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rec["http_status"] = out.status
    rec["content_type"] = out.content_type
    rec["final_url"] = out.final_url or url
    rec["waited_ms"] = out.waited_ms
    rec["attempts"] = out.attempts
    rec["bytes"] = len(out.content or b"")
    rec["truncated"] = out.truncated
    if not out.content:
        rec["error"] = "%s: %s" % (out.error_type, (out.error_message or "")[:300])
        return rec

    data = out.content
    det = sniff_format(data, out.content_type)
    rec["format"] = det.fmt
    rec["encoding"] = det.encoding
    if det.text_warning:
        rec["text_warning"] = det.text_warning
    ext = {"pdf": ".pdf", "html": ".html", "json": ".json", "xml_other": ".xml",
           "rss": ".xml", "atom": ".xml", "csv": ".csv", "text": ".txt"}.get(det.fmt, ".bin")
    if data.startswith(b"%PDF-"):
        ext = ".pdf"
    path = SNAP / (doc_id + ext)
    path.write_bytes(data)  # 原样落盘，不重新编码
    rec["snapshot"] = str(path.relative_to(ROOT)).replace("\\", "/")
    rec["sha256"] = sha256_bytes(data)
    if out.status and out.status >= 400:
        rec["error"] = "HTTP_%d" % out.status
    return rec


def snapshot_text(rec: dict) -> str:
    """把 snapshot 解码成 str（用 se_v06.detect 的编码判定链）。"""
    p = ROOT / rec["snapshot"]
    det = decode_bytes(p.read_bytes(), rec.get("content_type") or "")
    return p.read_bytes().decode(det.encoding if det.encoding else "utf-8", errors="replace")


def load_manifest() -> dict:
    p = CORPUS / "manifest.json"
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {"created_at": None, "docs": []}


def save_manifest(m: dict) -> None:
    (CORPUS / "manifest.json").write_text(
        json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")
