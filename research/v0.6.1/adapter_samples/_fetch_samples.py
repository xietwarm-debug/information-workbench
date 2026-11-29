"""
_fetch_samples.py —— v0.6.1 适配器真实样本取回脚本（一次性、可审计）

用途：为 `sdmx` / `github_releases` / `json_generic`（数组套数组）适配器取得**真实**响应片段，
存到本目录作为离线回归语料，并把每次请求的 URL/时间/字节/状态追加写进 `requests.jsonl`。

限速与预算（任务书硬性要求）：
- 每个主机两次请求之间 ≥2.5s；
- 每个主机 ≤3 次请求；
- 只取 1 个"小"数据集（带过滤条件，避免几 MB 的整表）。

脚本本身不进入生产代码，只是证据生成器。跑法（在 backend/ 下）：
    ..\\.venv\\Scripts\\python.exe -X utf8 ..\\research\\v0.6.1\\adapter_samples\\_fetch_samples.py
    ... _fetch_samples.py --only worldbank_indicator.json
"""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import httpx

OUT = Path(__file__).parent
LOG = OUT / "requests.jsonl"
MIN_INTERVAL = 2.5
MAX_PER_HOST = 3

# 普通浏览器 UA：World Bank / GitHub 对非浏览器 UA 的 .atom 与 API 会直接断连（实测：
# httpx 默认 UA → RemoteProtocolError，浏览器 UA → 200）。这不是"伪装绕过封禁"，
# 只是拿到公开文档里承诺的公开资源；任何 403/robots 禁止仍按策略不采。
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0.0.0 Safari/537.36")

_last: dict[str, float] = {}
_count: dict[str, int] = {}


def _throttle(host: str) -> None:
    if _count.get(host, 0) >= MAX_PER_HOST:
        raise RuntimeError("主机 %s 已达 %d 次上限" % (host, MAX_PER_HOST))
    gap = time.monotonic() - _last.get(host, 0.0)
    if gap < MIN_INTERVAL:
        time.sleep(MIN_INTERVAL - gap)
    _last[host] = time.monotonic()
    _count[host] = _count.get(host, 0) + 1


def grab(name: str, url: str, *, accept: str = "*/*", max_bytes: int = 900_000,
         headers: dict | None = None, ua: str | None = None) -> bool:
    host = urlsplit(url).hostname or ""
    try:
        _throttle(host)
    except RuntimeError as exc:
        print("[skip] %s" % exc)
        return False
    h = {"User-Agent": ua or UA, "Accept": accept, "Accept-Language": "en;q=0.9"}
    h.update(headers or {})
    t0 = datetime.now(timezone.utc)
    try:
        with httpx.Client(timeout=httpx.Timeout(45.0, connect=15.0), follow_redirects=True,
                          headers=h, http2=False) as c:
            r = c.get(url)
            body = r.content[:max_bytes]
        rec = {"sample": name, "url": url, "requested_at": t0.isoformat(),
               "status": r.status_code, "content_type": r.headers.get("content-type", ""),
               "bytes": len(r.content), "saved_bytes": len(body),
               "truncated": len(r.content) > len(body),
               "final_url": str(r.url), "elapsed_ms": int(r.elapsed.total_seconds() * 1000),
               "accept": accept}
        ok = r.status_code == 200
        if ok:
            (OUT / name).write_bytes(body)
        else:
            rec["body_head"] = body[:300].decode("utf-8", "replace")
        rec["saved"] = bool(ok)
    except Exception as exc:  # noqa: BLE001
        rec = {"sample": name, "url": url, "requested_at": t0.isoformat(), "accept": accept,
               "error": "%s: %s" % (type(exc).__name__, str(exc)[:300]), "saved": False}
        ok = False
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(("[ok] " if ok else "[fail] ") + json.dumps(rec, ensure_ascii=False)[:420])
    return ok


REQUESTS = [
    # 1. World Bank：`[meta, [rows]]` 数组套数组（09 文档 §3.2 点名的反例形态）
    #    Cloudflare 对"浏览器 UA"直接发 JS 挑战 → 必须用非浏览器 UA（实测 429 + "Just a moment"）
    ("worldbank_indicator.json",
     "https://api.worldbank.org/v2/country/DE/indicator/NY.GDP.MKTP.CD?format=json&per_page=3",
     "application/json", "InformationWorkbench/0.6.1 (adapter-sample)",
     "python-httpx/0.28"),
    # 2. Eurostat SDMX-ML 2.1 generic（Accept 必须是 SDMX 版本化 MIME，否则 406）
    ("eurostat_sdmx_ml.xml",
     "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/nama_10_gdp"
     "?geo=DE&time=2023&format=SDMX",
     "application/vnd.sdmx.genericdata+xml;version=2.1", None, None),
    # 3. Eurostat JSON-stat 2.0（同一数据集，验证 json_generic 结构化兜底）
    ("eurostat_jsonstat.json",
     "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/nama_10_gdp"
     "?geo=DE&time=2023&format=JSON", "application/json", None, None),
    # 4. OECD SDMX-JSON 2.0（sdmx.oecd.org 的 /data 端点只认 format=jsondata）
    ("oecd_sdmx_json.json",
     "https://sdmx.oecd.org/public/rest/data/OECD.SDD.STES,DSD_STES@DF_FINMARK,4.1/"
     "DEU.M.BTE.Q?startPeriod=2024-Q1&format=jsondata", "application/json", None, None),
    # 5. GitHub releases.atom（github_releases 首选通道）
    ("github_flask_releases.atom",
     "https://github.com/pallets/flask/releases.atom", "application/atom+xml", None, None),
    # 6. BIS SDMX-ML 2.1（Eurostat/OECD 都不通时的 SDMX-ML 备份证据源）
    ("bis_sdmx_ml.xml",
     "https://stats.bis.org/api/v2/data/dataflow/BIS/WS_LONG_CPI/1.0/M.."
     "?startPeriod=2024-01&endPeriod=2024-01&format=genericdata",
     "application/vnd.sdmx.genericdata+xml;version=2.1", None, None),
    # 7. BIS SDMX-JSON（同一数据流的 JSON 形态，用于 SDMX-JSON 解析回归）
    ("bis_sdmx_json.json",
     "https://stats.bis.org/api/v2/data/dataflow/BIS/WS_LONG_CPI/1.0/M.."
     "?startPeriod=2024-01&endPeriod=2024-01&format=jsondata",
     "application/json", None, None),
]


if __name__ == "__main__":
    only = set()
    if "--only" in sys.argv:
        only = set(sys.argv[sys.argv.index("--only") + 1].split(","))
    for entry in REQUESTS:
        name, url, accept = entry[0], entry[1], entry[2]
        note = entry[3] if len(entry) > 3 else None
        ua = entry[4] if len(entry) > 4 else None
        if only and name not in only:
            continue
        grab(name, url, accept=accept, headers={"From": note} if note else None, ua=ua)
    print("\n--- 请求清单（全量日志见 requests.jsonl）---")
    if LOG.exists():
        for line in LOG.read_text(encoding="utf-8").splitlines():
            d = json.loads(line)
            print("%-28s %-5s %-7s %s" % (d["sample"], d.get("status"), d.get("bytes"),
                                          d["url"][:105]))
