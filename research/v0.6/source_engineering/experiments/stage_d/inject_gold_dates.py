"""
inject_gold_dates.py — 把人工核定的 gold_date 写进 corpus/manifest.json（任务书要求 gold_date 落在 manifest 里）。

来源：experiments/stage_d/gold_dates.json（每条都带 evidence，evidence 是页面上肉眼可见的日期文字）。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import corpus_lib as L  # noqa: E402


def main() -> int:
    dates = json.loads((L.EXPDIR / "gold_dates.json").read_text(encoding="utf-8"))
    manifest = L.load_manifest()
    n = 0
    missing = []
    for d in manifest["docs"]:
        gd = dates.get(d["id"])
        if gd is None:
            if d.get("snapshot"):
                missing.append(d["id"])
            continue
        d["gold_date"] = gd.get("gold_date")
        d["gold_date_evidence"] = gd.get("evidence")
        d["gold_date_confidence"] = gd.get("confidence")
        n += 1
    # 语料级元数据
    docs = [d for d in manifest["docs"] if d.get("sha256")]
    manifest["corpus_meta"] = {
        "docs_with_bytes": len(docs),
        "formats": {f: sum(1 for d in docs if d.get("format") == f)
                    for f in sorted({d.get("format") for d in docs if d.get("format")})},
        "languages": {l: sum(1 for d in docs if d.get("language") == l)
                      for l in sorted({d.get("language") for d in docs if d.get("language")})},
        "strata": {s: sum(1 for d in docs if d.get("stratum") == s)
                   for s in sorted({d.get("stratum") for d in docs if d.get("stratum")})},
        "total_bytes": sum(d["bytes"] for d in docs),
        "gold_excluded_from_accuracy": [d["id"] for d in docs
                                        if not (d.get("gold") or {}).get("include_in_accuracy", False)],
        "report": "_notes/stage_d_extraction_report.md",
        "results": "records/stage_d_extraction_results.jsonl",
        "corpus_build_requests": "records/stage_d_fetch_accounting.json",
    }
    L.save_manifest(manifest)
    print("injected gold_date for %d docs; docs missing gold_date entry: %s" % (n, missing))
    print(json.dumps(manifest["corpus_meta"], ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
