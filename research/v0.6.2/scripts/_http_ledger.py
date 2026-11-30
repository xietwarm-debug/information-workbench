"""_http_ledger.py —— 真实网络请求台账（Phase D 纪律：每一次真实请求都要留痕）

写入 `research/v0.6.2/records/http_ledger.jsonl`（一行一次请求：谁发的、发给谁、
什么时候、状态码、字节数、耗时、是否被限速等待）。`fulltext_repair.py` 与
`build_corpus_v062.py` 共用，台账因此是**跨脚本统一**的（审计可直接数行）。

纪律：
  * 同一主机两次真实请求之间的间隔 ≥ `min_interval_sec`（默认 2.0s）；
  * 单次运行总请求数 ≤ `max_requests`（默认 120）；
  * 超限不"偷偷继续"，而是抛 `LedgerBudgetExceeded`，由调用方收尾。
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

RECORDS = Path(__file__).resolve().parents[1] / "records"
LEDGER = RECORDS / "http_ledger.jsonl"


class LedgerBudgetExceeded(RuntimeError):
    pass


class RateLimitedFetcher:
    """给 `client.get(url)` 套上"限速 + 计数 + 台账"的外壳。"""

    def __init__(self, client, *, min_interval_sec: float = 2.0, max_requests: int = 120,
                 script: str = "unknown", ledger_path: Path | None = None,
                 user_agent: str = "IW-research/0.6.2 (+phase-D collection audit)"):
        self.client = client
        self.min_interval = float(min_interval_sec)
        self.max_requests = int(max_requests)
        self.script = script
        self.ledger = ledger_path or LEDGER
        self.user_agent = user_agent
        self.requests = 0
        self._last_by_host: dict[str, float] = {}
        self.hosts: dict[str, int] = {}
        self.statuses: dict[str, int] = {}
        self.errors = 0

    # ------------------------------------------------------------------ 工具
    @staticmethod
    def host(url: str) -> str:
        return (urlparse(url).hostname or "").lower()

    def _wait(self, host: str) -> float:
        gap = time.time() - self._last_by_host.get(host, 0.0)
        waited = 0.0
        if gap < self.min_interval:
            waited = round(self.min_interval - gap, 3)
            time.sleep(waited)
        self._last_by_host[host] = time.time()
        return waited

    def _log(self, **row) -> None:
        row.setdefault("ts", datetime.now(timezone.utc).isoformat())
        row.setdefault("script", self.script)
        self.ledger.parent.mkdir(parents=True, exist_ok=True)
        with self.ledger.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    # ------------------------------------------------------------------ 抓取
    def text(self, url: str) -> str | None:
        """返回解码后的文本；失败返回 None（失败也进台账）。"""
        if self.requests >= self.max_requests:
            raise LedgerBudgetExceeded("达到本次运行请求上限 %d" % self.max_requests)
        host = self.host(url)
        waited = self._wait(host)
        self.requests += 1
        self.hosts[host] = self.hosts.get(host, 0) + 1
        t0 = time.time()
        status, size, err = None, 0, None
        try:
            out = self.client.get(url)
            status = getattr(out, "status", None)
            body = getattr(out, "content", None) or b""
            size = len(body)
            self.statuses[str(status)] = self.statuses.get(str(status), 0) + 1
            if not getattr(out, "ok", False):
                err = getattr(out, "error_type", None) or "not_ok"
                return None
            ctype = ""
            try:
                ctype = (getattr(out, "headers", {}) or {}).get("content-type", "") or ""
            except Exception:  # noqa: BLE001
                ctype = ""
            if "pdf" in ctype.lower():
                return None
            return body.decode("utf-8", "replace")
        except Exception as exc:  # noqa: BLE001 —— 单次失败不中断整轮
            err = "%s: %s" % (type(exc).__name__, str(exc)[:160])
            self.errors += 1
            return None
        finally:
            self._log(url=url, host=host, status=status, bytes=size,
                      elapsed_ms=int((time.time() - t0) * 1000), waited_ms=int(waited * 1000),
                      error=err, n=self.requests)

    def summary(self) -> dict:
        return {"requests": self.requests, "hosts": dict(self.hosts),
                "statuses": dict(self.statuses), "errors": self.errors,
                "min_interval_sec": self.min_interval,
                "max_requests": self.max_requests, "ledger": str(self.ledger)}
