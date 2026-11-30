"""
r2_common.py —— Gemini 第二轮（107 条）隔离集成用的公共设施。

设计要点（为什么这样做）：

1. **只读上游、只写自己的目录**：上游证据目录 `E:\\Work\\Knowledge-OS\\...\\evidence\\` 是
   审计方的只读交付物，本脚本只用 `mode="r"` 打开；所有产出落在
   `research/v0.6.2/round2/` 与 `research/v0.6.2/records/` 下，保证与其它 Phase
   （B/C/D/E/F）的工作区互不覆盖。

2. **HTTP 台账必须是"一行一次真实请求"**：审计要的是可复核的事实（最终 URL、MIME、状态码、
   字节数、耗时、重定向次数），不是脚本结论。因此 `probe()` 内部先落地台账再返回结果，
   任何后续分析失败都不会让"这次请求发生过"这件事消失。

3. **限速是硬约束不是礼貌**：`LEDGER` 按 host 记录上次请求时间，`probe()` 会强制
   `MIN_INTERVAL_S`（2s）间隔；`Budget` 同时限制单源请求次数与总量，超预算直接抛异常，
   不允许"先抓了再说"。这是任务书的红线（≥2s/主机、≤3 请求/源、≤40 请求/总量）。

4. **不引入 requests**：后端 venv 没有 requests（v0.6.1 也刻意没装），这里用 urllib，
   保证脚本在后端 venv 与研究 venv 里都能跑。
"""
from __future__ import annotations

import gzip
import io
import json
import os
import time
import urllib.error
import urllib.request
import zlib
from datetime import datetime, timezone
from pathlib import Path

# ---------------------------------------------------------------- 路径
HERE = Path(__file__).resolve().parent                 # research/v0.6.2/round2/scripts
R2 = HERE.parent                                       # research/v0.6.2/round2
REPO = HERE.parents[3]                                 # information-workbench 仓库根
RECORDS = REPO / "research" / "v0.6.2" / "records"
REPRO = RECORDS / "r2_repro"
REGISTER = REPO / "research" / "v0.6.2" / "register"
DATA = R2 / "data"
EVID = R2 / "evidence"
LEDGER_PATH = RECORDS / "round2_http_ledger.jsonl"

UPSTREAM = Path(r"E:\Work\Knowledge-OS\information-workbench-audit\docs\audit\v0.6.1\evidence")
UP_REVIEW = UPSTREAM / "round2_records_review_copy.json"
UP_RECOMPUTED = UPSTREAM / "round2_recomputed.json"
UP_CORRECTIONS = UPSTREAM / "round2_04_PREVIOUS_REGISTRY_CORRECTIONS.json"
UP_HANDOFF = UPSTREAM / "round2_09_IMPLEMENTATION_HANDOFF.md"
UP_ZIP = UPSTREAM / "round2_original.zip"

#: 上游第二轮压缩包在我方工作区的解压落点（只解压一次，之后全部只读引用）
UNZIP_DIR = R2 / "upstream"

for _d in (DATA, EVID, RECORDS, REPRO, REGISTER, UNZIP_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------- 预算 / 限速
MIN_INTERVAL_S = 2.0        # 任务书：≥2s/主机
MAX_PER_SOURCE = 3          # 任务书：每次 ≤3 请求
MAX_TOTAL = 40              # 任务书：总量 ≤40 请求


class BudgetExceeded(RuntimeError):
    pass


class Budget:
    """请求预算：总量 + 单源条数，双闸门。"""

    def __init__(self, total: int = MAX_TOTAL, per_source: int = MAX_PER_SOURCE):
        self.total_limit = total
        self.per_source_limit = per_source
        self.total = 0
        self.by_source: dict[str, int] = {}

    def take(self, source_id: str) -> None:
        if self.total >= self.total_limit:
            raise BudgetExceeded("总量预算已用尽 %d/%d" % (self.total, self.total_limit))
        n = self.by_source.get(source_id, 0)
        if n >= self.per_source_limit:
            raise BudgetExceeded("%s 单源预算已用尽 %d/%d" % (source_id, n, self.per_source_limit))
        self.by_source[source_id] = n + 1
        self.total += 1

    def snapshot(self) -> dict:
        return {"total": self.total, "total_limit": self.total_limit,
                "per_source_limit": self.per_source_limit,
                "by_source": dict(sorted(self.by_source.items()))}


_LAST_HIT: dict[str, float] = {}


def _throttle(host: str) -> None:
    prev = _LAST_HIT.get(host)
    if prev is not None:
        wait = MIN_INTERVAL_S - (time.time() - prev)
        if wait > 0:
            time.sleep(wait)
    _LAST_HIT[host] = time.time()


# ---------------------------------------------------------------- 台账
def ledger_append(row: dict) -> None:
    """追加一行 JSONL。`ensure_ascii=False` 保证中文样本可读、可 diff。"""
    with LEDGER_PATH.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def ledger_totals() -> dict:
    """
    累计口径：**本轮**（第二轮集成）所有阶段向真实网络发出的请求总数。

    为什么不用单次运行计数：任务书的总量红线（≤40）是"这一轮集成"的预算，
    分阶段跑脚本时单次计数会低估真实消耗。这里直接数台账行数，任何阶段
    （explore / endpoint_verify / sample）的请求都逃不掉。
    """
    if not LEDGER_PATH.exists():
        return {"rows": 0, "by_phase": {}, "by_source": {}, "hosts": {}}
    by_phase: dict[str, int] = {}
    by_source: dict[str, int] = {}
    hosts: dict[str, int] = {}
    rows = 0
    with LEDGER_PATH.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            rows += 1
            by_phase[r.get("phase") or "-"] = by_phase.get(r.get("phase") or "-", 0) + 1
            sid = r.get("source_id") or "-"
            by_source[sid] = by_source.get(sid, 0) + 1
            h = r.get("host") or "-"
            hosts[h] = hosts.get(h, 0) + 1
    over = sorted(k for k, v in by_source.items() if v > MAX_PER_SOURCE)
    return {"rows": rows, "by_phase": dict(sorted(by_phase.items())),
            "by_source": dict(sorted(by_source.items())), "hosts": dict(sorted(hosts.items())),
            "per_source_over_limit": over, "within_budget": rows <= MAX_TOTAL and not over}


def _decode_body(raw: bytes, headers: dict) -> str:
    enc = (headers.get("Content-Encoding") or "").lower()
    if enc == "gzip":
        try:
            raw = gzip.decompress(raw)
        except Exception:  # noqa: BLE001
            pass
    elif enc == "deflate":
        try:
            raw = zlib.decompress(raw)
        except Exception:  # noqa: BLE001
            pass
    ctype = (headers.get("Content-Type") or "")
    charset = "utf-8"
    if "charset=" in ctype:
        charset = ctype.split("charset=")[-1].split(";")[0].strip() or "utf-8"
    try:
        return raw.decode(charset, "replace")
    except LookupError:
        return raw.decode("utf-8", "replace")


def probe(url: str, *, source_id: str, purpose: str, budget: Budget | None = None,
          accept: str | None = None, timeout: int = 30, save_as: str | None = None,
          phase: str = "probe") -> dict:
    """
    发一次真实请求并把**事实**写进台账。

    返回 dict 里 `ok` 只表示"拿到了 2xx 响应体"，业务层是否算"样本达标"由调用方判定；
    这条边界是刻意的：审计报告里"200 但解析不出条目"必须能和"404"区分开。
    """
    from urllib.parse import urlsplit
    host = urlsplit(url).hostname or ""
    if budget is not None:
        budget.take(source_id)
    _throttle(host)

    headers = {"User-Agent": "iw-v062-r2/0.6.2 (+research probe; contact: ops@example.invalid)",
               "Accept-Language": "en,zh-CN;q=0.8"}
    if accept:
        headers["Accept"] = accept
    req = urllib.request.Request(url, headers=headers)
    t0 = time.time()
    status = -1
    resp_headers: dict[str, str] = {}
    body = b""
    final_url = url
    error = None
    redirects = 0
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            status = r.status
            resp_headers = dict(r.headers)
            final_url = r.geturl()
            body = r.read()
    except urllib.error.HTTPError as e:
        status = e.code
        resp_headers = dict(e.headers or {})
        final_url = getattr(e, "url", url) or url
        try:
            body = e.read() or b""
        except Exception:  # noqa: BLE001
            body = b""
    except Exception as e:  # noqa: BLE001  —— 网络层失败（DNS/TLS/超时）
        error = "%s: %s" % (type(e).__name__, e)
    elapsed_ms = int((time.time() - t0) * 1000)
    if final_url and final_url != url:
        redirects = 1

    text = _decode_body(body, resp_headers) if body else ""
    row = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "phase": phase,
        "purpose": purpose,
        "source_id": source_id,
        "requested_url": url,
        "final_url": final_url,
        "http_status": status,
        "mime": (resp_headers.get("Content-Type") or "").split(";")[0].strip() or None,
        "content_type_header": resp_headers.get("Content-Type"),
        "bytes": len(body),
        "elapsed_ms": elapsed_ms,
        "redirects": redirects,
        "host": host,
        "ok": bool(200 <= status < 300 and body),
        "error": error,
        "rate_limit_headers": {k: v for k, v in resp_headers.items()
                               if k.lower().startswith(("x-ratelimit", "retry-after"))},
    }
    if save_as:
        p = EVID / save_as
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(body)
        row["saved_as"] = str(p.relative_to(REPO)).replace("\\", "/")
    ledger_append(row)
    out = dict(row)
    out["text"] = text
    return out


# ---------------------------------------------------------------- IO
def load_json(p: Path):
    return json.loads(Path(p).read_text(encoding="utf-8-sig"))


def dump_json(p: Path, obj) -> None:
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=False) + "\n",
                 encoding="utf-8")


def ensure_unzipped() -> Path:
    """把上游 zip 解压到我方工作区（保留原始文件名），供复算脚本只读使用。"""
    marker = UNZIP_DIR / "02_NEW_SOURCE_REGISTRY.json"
    if marker.exists():
        return UNZIP_DIR
    import zipfile
    with zipfile.ZipFile(UP_ZIP) as zf:
        names = zf.namelist()
        for n in names:
            safe = Path(n).name
            if not safe:
                continue
            (UNZIP_DIR / safe).write_bytes(zf.read(n))
    return UNZIP_DIR


def zip_sha256() -> str:
    import hashlib
    h = hashlib.sha256()
    with UP_ZIP.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_file(p: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    with Path(p).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()
