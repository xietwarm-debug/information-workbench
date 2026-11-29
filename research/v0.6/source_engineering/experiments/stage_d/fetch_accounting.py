"""
fetch_accounting.py — 统计"语料构建一共向外发了多少请求"，用于报告里的礼貌性交代。

口径：
  document_requests = manifest 中带 fetched_at 的记录数（每条 = 一次 doc GET，含 202/403/0 字节的失败尝试）
  robots_probes     = corpus/robots_cache.json 中的条数（每 host 只探一次，且与正文请求共用同一 2s 限速器）
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import corpus_lib as L  # noqa: E402


def main() -> int:
    m = L.load_manifest()
    docs = m["docs"]
    attempted = [d for d in docs if d.get("fetched_at")]
    ok = [d for d in docs if d.get("sha256")]
    robots = json.loads((L.CORPUS / "robots_cache.json").read_text(encoding="utf-8"))
    hosts = sorted({(d.get("final_url") or d["url"]).split("/")[2] for d in attempted})
    failed = [(d["id"], d.get("http_status"), d.get("error")) for d in attempted if not d.get("sha256")]
    out = {
        "document_requests": len(attempted),
        "documents_with_bytes": len(ok),
        "robots_probes": len(robots),
        "hosts_contacted": len(hosts),
        "host_list": hosts,
        "total_external_requests": len(attempted) + len(robots),
        "failed_attempts": failed,
        "rate_limit": "se_v06.fetch.HostRateLimiter(min_interval=2.0) — 同一 host 两次请求间隔 >=2s",
        "robots_status": {h: v.get("status") for h, v in robots.items()},
        "note": ("任务书限值：每 host 每 2 秒最多 1 次（已由 HostRateLimiter 强制）+ 语料构建外部抓取 <=40 次。"
                 "本实验 document_requests 已用满 40 次；robots.txt 探测单独计数（每 host 一次、同样受限速器约束、结果缓存复用）。"),
    }
    (L.RECORDS / "stage_d_fetch_accounting.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
