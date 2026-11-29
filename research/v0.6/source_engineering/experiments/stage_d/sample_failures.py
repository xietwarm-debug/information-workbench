"""
sample_failures.py — 打印具体失败样本的原文片段（报告 §5 的引文都来自这里，保证"逐字可验证"）。

用法：python experiments/stage_d/sample_failures.py
输出：records/stage_d_failure_quotes.json + 屏幕摘要
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import corpus_lib as L  # noqa: E402

from se_v06.html_extract import (extract_bs4_heuristic,  # noqa: E402
                                 extract_readability, extract_selector,
                                 extract_trafilatura)

try:
    from backend.app.processing.extract import extract_article as prod_extract_article
    PROD_OK = True
except Exception:  # noqa: BLE001
    PROD_OK = False

# (doc_id, adapter) —— 依据 records/stage_d_extraction_results.jsonl 里 error_class 挑出来的真实失败样本
CASES = [
    ("s3-openai-list", "trafilatura"),            # 反例列表页：被当成正文且判 usable
    ("s8-de-list", "production_layered"),         # 反例列表页：cookie 提示被当正文
    ("s1-stats-lirun", "readability"),            # 长文被截断
    ("s1-stats-nmjj", "bs4_heuristic"),           # 侧栏/导航混入
    ("s4-arxiv-1706-03762", "trafilatura"),       # arXivLabs 页脚被判为正文
    ("s7-apple-docs-swiftui", "trafilatura"),     # JS 空壳：静态只有框架壳文本
    ("s5-stats-houseprice", "selector_oracle"),   # 表格被拍平凡例（对照用）
    ("s2-xinhua-home", "bs4_heuristic"),          # 首页导航当正文
]


def run_one(doc: dict, adapter: str) -> dict:
    static, _ = "", ""
    if doc["snapshot"].endswith((".html", ".xml")):
        static = L.snapshot_text(doc)
    if adapter == "trafilatura":
        r = extract_trafilatura(static, doc["url"])
        return {"text": r.text, "title": r.title, "usable_self": r.ok}
    if adapter == "readability":
        r = extract_readability(static, doc["url"])
        return {"text": r.text, "title": r.title}
    if adapter == "bs4_heuristic":
        r = extract_bs4_heuristic(static, doc["url"])
        return {"text": r.text, "title": r.title}
    if adapter == "selector_oracle":
        sel = (doc.get("gold") or {}).get("selector") or "body"
        r = extract_selector(static, [sel], doc["url"])
        return {"text": r.text, "title": None}
    if adapter == "production_layered":
        res = prod_extract_article(url=doc["url"], html=static) if PROD_OK else None
        return {"text": res.content if res else "", "status": getattr(res, "status", None),
                "method": getattr(res, "method", None), "note": getattr(res, "note", None)}
    raise SystemExit("unknown adapter %s" % adapter)


def main() -> int:
    manifest = {d["id"]: d for d in L.load_manifest()["docs"] if d.get("snapshot")}
    gold_dir = L.GOLD
    out = []
    for did, adapter in CASES:
        doc = manifest.get(did)
        if not doc:
            continue
        gold = (gold_dir / (did + ".txt")).read_text(encoding="utf-8")
        r = run_one(doc, adapter)
        text = r.get("text") or ""
        head = text[:600].replace("\n", " ⏎ ")
        tail = text[-300:].replace("\n", " ⏎ ") if len(text) > 600 else ""
        rec = {
            "doc_id": did, "stratum": doc.get("stratum"), "adapter": adapter,
            "url": doc["url"], "gold_chars": len(gold), "extracted_chars": len(text),
            "extra": {k: v for k, v in r.items() if k not in ("text",)},
            "head_600": head, "tail_300": tail,
        }
        out.append(rec)
        print("\n=== %s / %s  (gold=%d, extracted=%d)" % (did, adapter, len(gold), len(text)))
        if rec["extra"]:
            print("    meta:", {k: (str(v)[:120]) for k, v in rec["extra"].items()})
        print("    HEAD:", head[:420])
        if tail:
            print("    TAIL:", tail[:220])
    (L.RECORDS / "stage_d_failure_quotes.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\nwrote %s" % (L.RECORDS / "stage_d_failure_quotes.json"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
