"""_fetch_github.py 鈥斺€?GitHub releases 鏍锋湰鍙栧洖锛坅tom 浼樺厛锛孯EST 鍏滃簳锛夛紝鍗曠嫭涓€娆″皾璇曘€?
github.com 鍦ㄦ湰鏈哄嚭鍙ｄ笂澶氭 ConnectTimeout锛堟湭鎷垮埌浠讳綍鍝嶅簲锛夛紝鍥犳涓?SDMX 鏍锋湰鍒嗗紑璺戯紝
渚夸簬鎶?璇锋眰澶辫触"涓?鍐呭澶辫触"鍖哄垎璁板綍銆備粛鐒舵槸姣忎富鏈?鈮? 娆°€侀棿闅?鈮?.5s銆?"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

OUT = Path(__file__).parent
LOG = OUT / "requests.jsonl"
TARGETS = [
    ("github_flask_releases.atom", "https://github.com/pallets/flask/releases.atom"),
    ("github_flask_releases_rest.json",
     "https://api.github.com/repos/pallets/flask/releases?per_page=3"),
    ("github_pallets_flask_releases.atom", "https://github.com/pallets/flask/releases.atom"),
]

with LOG.open("a", encoding="utf-8") as log:
    for name, url in TARGETS:
        t0 = datetime.now(timezone.utc)
        try:
            r = httpx.get(url, timeout=45, follow_redirects=True,
                          headers={"User-Agent": "InformationWorkbench/0.6.1 (adapter-sample)",
                                   "Accept": "*/*"})
            rec = {"sample": name, "url": url, "requested_at": t0.isoformat(),
                   "status": r.status_code, "content_type": r.headers.get("content-type", ""),
                   "bytes": len(r.content), "saved_bytes": len(r.content), "truncated": False,
                   "final_url": str(r.url),
                   "elapsed_ms": int(r.elapsed.total_seconds() * 1000), "accept": "*/*"}
            if r.status_code == 200:
                (OUT / name).write_bytes(r.content)
                rec["saved"] = True
                log.write(json.dumps(rec, ensure_ascii=False) + "\n")
                print("[ok]", name, len(r.content), r.headers.get("content-type"))
                break
            rec["saved"] = False
            rec["body_head"] = r.content[:200].decode("utf-8", "replace")
            print("[fail]", name, r.status_code)
        except Exception as exc:  # noqa: BLE001
            rec = {"sample": name, "url": url, "requested_at": t0.isoformat(),
                   "error": "%s: %s" % (type(exc).__name__, str(exc)[:200]), "saved": False}
            print("[err]", name, type(exc).__name__)
        log.write(json.dumps(rec, ensure_ascii=False) + "\n")
        time.sleep(2.5)

