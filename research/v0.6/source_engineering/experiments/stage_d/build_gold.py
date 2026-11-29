"""
build_gold.py — 生成 gold 标准（不发网络请求）。

输入：
  corpus/manifest.json + experiments/stage_d/gold_selectors.json
  S7 文档的 gold 来自 corpus/rendered/<id>.html（render_probe.py 的产物）
输出：
  corpus/gold/<id>.txt            统一空白归一化后的正文
  manifest.json 的 gold 块        {selector, gold_chars, gold_text_sha, verified_by, confidence, notes}
  corpus/gold_dates_candidates.json  顶部日期候选（供人工核对 gold_date）

空白归一化：re.sub(r"\s+", " ", text).strip()——正文长度/完整性一律在这个"归一化文本"上算，
避免"换行喂得多"就让完整率虚高。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import corpus_lib as L  # noqa: E402

from bs4 import BeautifulSoup  # noqa: E402

DROP = ("script", "style", "noscript", "svg", "template")
DATE_RE = re.compile(
    r"(20\d{2})\s*[-/年.]\s*(\d{1,2})\s*[-/月.]\s*(\d{1,2})\s*日?"
    r"(?:\s*[T\s]?\s*(\d{1,2}):(\d{2}))?")


def norm(t: str) -> str:
    return re.sub(r"\s+", " ", (t or "")).strip()


def html_text(html: str, selector: str) -> str:
    soup = BeautifulSoup(html, "lxml")
    for t in soup.find_all(DROP):
        t.decompose()
    nodes = soup.select(selector) if selector else []
    if not nodes:
        raise ValueError("selector matched nothing: %r" % selector)
    return norm("\n".join(n.get_text(" ", strip=True) for n in nodes))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--samples", type=int, default=3)
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    sel_cfg = json.loads((L.EXPDIR / "gold_selectors.json").read_text(encoding="utf-8"))["docs"]
    manifest = L.load_manifest()
    date_cands: dict[str, list[str]] = {}
    problems: list[str] = []

    for d in manifest["docs"]:
        if not d.get("snapshot"):
            continue
        did = d["id"]
        gold_path = L.GOLD / (did + ".txt")
        if d["snapshot"].endswith(".pdf"):
            import pymupdf
            doc = pymupdf.open(str(L.ROOT / d["snapshot"]))
            pages = doc.page_count
            raw = "\n".join(p.get_text("text") for p in doc)
            doc.close()
            gold = norm(raw)
            gold_path.write_text(gold, encoding="utf-8")
            d["gold"] = {
                "selector": None,
                "gold_chars": len(gold),
                "gold_text_sha": L.sha256_bytes(gold.encode("utf-8")),
                "verified_by": "pymupdf_fulltext_upper_bound",
                "confidence": "medium",
                "include_in_accuracy": True,
                "notes": "PDF：gold 为 PyMuPDF 全文（%d 页）抽取长度，作为“上限”参考；PDF 抽取器之间是同一后端的同口径对比" % pages,
            }
            if not args.quiet:
                print("%-26s PDF pages=%-3d gold_chars=%d" % (did, pages, len(gold)))
            continue

        cfg = sel_cfg.get(did)
        if not cfg:
            problems.append("no gold config for %s" % did)
            continue
        if cfg.get("rendered"):
            src = L.CORPUS / "rendered" / (did + ".html")
            if not src.exists():
                problems.append("missing rendered html for %s" % did)
                continue
            html = src.read_text(encoding="utf-8")
        else:
            html = L.snapshot_text(d)
        try:
            gold = html_text(html, cfg["selector"])
        except ValueError as exc:
            problems.append("%s: %s" % (did, exc))
            continue
        gold_path.write_text(gold, encoding="utf-8")
        d["gold"] = {
            "selector": cfg["selector"],
            "rendered_source": bool(cfg.get("rendered")),
            "gold_chars": len(gold),
            "gold_text_sha": L.sha256_bytes(gold.encode("utf-8")),
            "verified_by": "manual_inspection",
            "confidence": cfg.get("confidence", "low"),
            "include_in_accuracy": bool(cfg.get("include", False)),
            "notes": cfg.get("notes", ""),
        }
        # 日期候选（供人工核对，不自动定案）
        cands = []
        for m in DATE_RE.finditer(gold[:4000]):
            s = "%s-%02d-%02d" % (m.group(1), int(m.group(2)), int(m.group(3)))
            if s not in cands:
                cands.append(s)
        date_cands[did] = cands[:4]

        if not args.quiet:
            print("\n=== %-26s %-10s gold_chars=%6d  sel=%s" % (did, cfg.get("confidence"), len(gold), cfg["selector"]))
            lines = [l for l in gold.splitlines() if l.strip()][:args.samples]
            for l in lines:
                print("   | %s" % l[:150])
            print("   date candidates: %s" % cands[:4])

    manifest["doc_count"] = sum(1 for d in manifest["docs"] if d.get("sha256"))
    L.save_manifest(manifest)
    (L.CORPUS / "gold_dates_candidates.json").write_text(
        json.dumps(date_cands, ensure_ascii=False, indent=2), encoding="utf-8")
    if problems:
        print("\nPROBLEMS:")
        for p in problems:
            print("  -", p)
    print("\nmanifest updated: %d docs; gold files in %s" % (manifest["doc_count"], L.GOLD))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
