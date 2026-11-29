"""
cli.py — se_v06 命令行入口。

用法示例：
  python -m se_v06.cli probe --url https://arxiv.org/rss/cs.AI --kind rss
  python -m se_v06.cli benchmark --registry sources/candidates_v06.json --out records/bench.jsonl
  python -m se_v06.cli summarize --records records/bench.jsonl --out report.md
  python -m se_v06.cli validate --schema sources/schema.json --data sources/candidates.json
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from .fetch import DEFAULT_UA, HttpClient
from .probe import Candidate, probe_candidate
from .report import load_records, summarize, write_csv
from . import report as report_mod


def _mk_client(args) -> HttpClient:
    return HttpClient(user_agent=args.user_agent, min_interval=args.min_interval,
                      retries=args.retries,
                      timeout=(args.connect_timeout, args.read_timeout))


def cmd_probe(args) -> int:
    http = _mk_client(args)
    cand = Candidate(
        candidate_id=args.candidate_id or "adhoc",
        display_name=args.name or args.url,
        organization=args.org or "",
        publisher=args.org or "",
        country=args.country or "",
        domain_category=args.category or "adhoc",
        endpoint=args.url,
        endpoint_kind=args.kind,
    )
    rec = probe_candidate(cand, http, detail=not args.no_detail)
    print(json.dumps(rec, ensure_ascii=False, indent=2))
    return 0 if rec["levels"]["sample_obtained"] else 2


def cmd_benchmark(args) -> int:
    reg = json.loads(Path(args.registry).read_text(encoding="utf-8"))
    raw = reg["sources"] if isinstance(reg, dict) else reg
    cands = [Candidate(**c) for c in raw]
    if args.only_category:
        cands = [c for c in cands if c.domain_category in set(args.only_category)]
    if args.only_id:
        want = set(args.only_id)
        cands = [c for c in cands if c.candidate_id in want]
    if args.limit:
        cands = cands[: args.limit]
    print("[benchmark] candidates=%d concurrency=%d min_interval=%.1fs" %
          (len(cands), args.concurrency, args.min_interval), flush=True)

    http = _mk_client(args)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    snapshots: dict = {}
    done = 0
    t0 = time.monotonic()
    with open(out_path, "a", encoding="utf-8") as fh, \
            ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        futs = {pool.submit(probe_candidate, c, http, detail=not args.no_detail,
                            store_snapshots=snapshots): c for c in cands}
        for fut in as_completed(futs):
            c = futs[fut]
            try:
                rec = fut.result()
            except Exception as exc:  # noqa: BLE001
                rec = {"candidate_id": c.candidate_id, "display_name": c.display_name,
                       "endpoint": c.endpoint, "error": "%s: %s" % (type(exc).__name__, exc),
                       "levels": {}, "tested_at": None}
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fh.flush()
            done += 1
            lv = rec.get("levels") or {}
            print("[%d/%d] %-34s %-22s http=%-5s fmt=%-9s parse=%s %s" % (
                done, len(cands), c.candidate_id[:34], c.display_name[:22],
                (rec.get("request") or {}).get("status"),
                (rec.get("detect") or {}).get("format"),
                lv.get("sample_parsed"),
                "" if not rec.get("failure") else "| " + str(rec["failure"].get("reason"))[:40],
            ), flush=True)
    elapsed = time.monotonic() - t0
    print("[benchmark] done in %.1fs, requests=%s retries=%s bytes=%s" % (
        elapsed, http.stats["requests"], http.stats["retries"], http.stats["bytes"]))
    if args.snapshot_out and snapshots:
        Path(args.snapshot_out).write_text(json.dumps(snapshots, ensure_ascii=False, indent=2),
                                           encoding="utf-8")
    return 0


def cmd_summarize(args) -> int:
    recs = load_records(args.records)
    s = summarize(recs)
    print(json.dumps({k: v for k, v in s.items() if k not in ("by_category",)}, ensure_ascii=False, indent=2))
    Path(args.out_json).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out_json).write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.out_md:
        md = ["# 采集基准汇总\n", "```json\n", json.dumps(s, ensure_ascii=False, indent=2), "\n```\n",
              "\n## 逐源明细\n\n", report_mod.markdown_table(recs, limit=args.limit)]
        Path(args.out_md).write_text("".join(md), encoding="utf-8")
    if args.out_csv:
        write_csv(recs, args.out_csv)
    return 0


def cmd_validate(args) -> int:
    from .gemini_validate import validate_file

    result = validate_file(args.schema, args.data, resume_state=args.resume_state,
                           out_dir=args.out_dir)
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))
    return 0 if result["summary"]["errors"] == 0 else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="se_v06", description="Information Workbench v0.6 信息源验证工具")
    sub = p.add_subparsers(dest="cmd", required=True)

    common = dict()
    for name in ("probe", "benchmark"):
        pass

    def add_net_opts(sp):
        sp.add_argument("--min-interval", type=float, default=2.0,
                        help="同一主机最小请求间隔秒（下限 1.0）")
        sp.add_argument("--connect-timeout", type=int, default=10)
        sp.add_argument("--read-timeout", type=int, default=30)
        sp.add_argument("--retries", type=int, default=2)
        sp.add_argument("--user-agent", default=DEFAULT_UA)

    sp = sub.add_parser("probe", help="探测单个入口")
    sp.add_argument("--url", required=True)
    sp.add_argument("--kind", default="rss")
    sp.add_argument("--candidate-id")
    sp.add_argument("--name")
    sp.add_argument("--org")
    sp.add_argument("--country")
    sp.add_argument("--category")
    sp.add_argument("--no-detail", action="store_true")
    add_net_opts(sp)
    sp.set_defaults(func=cmd_probe)

    sp = sub.add_parser("benchmark", help="批量探测候选清单")
    sp.add_argument("--registry", required=True)
    sp.add_argument("--out", required=True)
    sp.add_argument("--concurrency", type=int, default=4)
    sp.add_argument("--limit", type=int, default=0)
    sp.add_argument("--only-category", nargs="*")
    sp.add_argument("--only-id", nargs="*")
    sp.add_argument("--no-detail", action="store_true")
    sp.add_argument("--snapshot-out")
    add_net_opts(sp)
    sp.set_defaults(func=cmd_benchmark)

    sp = sub.add_parser("summarize", help="聚合实验记录")
    sp.add_argument("--records", required=True)
    sp.add_argument("--out-json", required=True)
    sp.add_argument("--out-md")
    sp.add_argument("--out-csv")
    sp.add_argument("--limit", type=int, default=300)
    sp.set_defaults(func=cmd_summarize)

    sp = sub.add_parser("validate", help="校验 Gemini/自建候选集（Stage G）")
    sp.add_argument("--schema", required=True)
    sp.add_argument("--data", required=True)
    sp.add_argument("--resume-state")
    sp.add_argument("--out-dir", default="records/gemini_validation")
    sp.set_defaults(func=cmd_validate)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
