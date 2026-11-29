"""
build_corpus.py — Stage D 语料构建器（唯一允许发网络请求的脚本）。

用法：
  # 抓取候选清单里尚未成功的文档（默认全部）
  python experiments/stage_d/build_corpus.py
  # 只抓指定 id（manifest 里记录的"可复现命令"就是这种调用）
  python experiments/stage_d/build_corpus.py --ids s1-gov-001,s3-openai-001
  # 只看 robots 判定，不发正文请求
  python experiments/stage_d/build_corpus.py --ids s1-gov-001 --dry

合规与礼貌：
  * 每个主机 ≥2s 一次（se_v06.fetch.HostRateLimiter）；串行，不开并发；
  * 抓取前 robots.txt 判定（缓存在 corpus/robots_cache.json，每主机只探一次）；
  * robots 明确 Disallow 的 URL 不抓，记录 status=disallowed 并换页。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import corpus_lib as L  # noqa: E402

CANDIDATES = Path(__file__).resolve().parent / "candidates.json"


def load_candidates() -> list[dict]:
    if not CANDIDATES.exists():
        return []
    return json.loads(CANDIDATES.read_text(encoding="utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids", default="")
    ap.add_argument("--group", default="")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--force", action="store_true", help="已成功的也重抓（会多一次请求，慎用）")
    args = ap.parse_args()

    cands = load_candidates()
    if args.ids:
        want = [x.strip() for x in args.ids.split(",") if x.strip()]
        cands = [c for c in cands if c["id"] in want]
    elif args.group:
        cands = [c for c in cands if c.get("group") == args.group]
    if not cands:
        print("no candidates selected", file=sys.stderr)
        return 2

    manifest = L.load_manifest()
    done = {d["id"] for d in manifest["docs"] if d.get("sha256")}
    if manifest.get("created_at") is None:
        manifest["created_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")

    by_id = {d["id"]: d for d in manifest["docs"]}
    n_req = 0
    for c in cands:
        cid = L.safe_id(c["id"])
        if cid in done and not args.force:
            print("[skip done] %s" % cid)
            continue
        rec = L.fetch_document(c, dry=args.dry)
        if not args.dry and rec.get("fetched_at"):
            n_req += 1
        by_id[cid] = rec
        print("[%-16s] %s status=%s bytes=%s fmt=%s robots=%s -> %s"
              % (rec.get("stratum") or "?", cid, rec.get("http_status"), rec.get("bytes"),
                 rec.get("format"), (rec.get("robots") or {}).get("status"),
                 rec.get("snapshot") or rec.get("error")))

    manifest["docs"] = sorted(by_id.values(), key=lambda d: (d.get("stratum") or "", d["id"]))
    manifest["doc_count"] = sum(1 for d in manifest["docs"] if d.get("sha256"))
    L.save_manifest(manifest)
    print("\nfetched this run: %d document requests; manifest docs with bytes: %d"
          % (n_req, manifest["doc_count"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
