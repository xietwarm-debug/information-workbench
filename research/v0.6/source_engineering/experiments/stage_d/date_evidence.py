"""
date_evidence.py — 打印每个文档的"日期证据"，供人工核定 manifest 里的 gold_date。

只打印证据，不做判定：
  * meta/JSON-LD/<time> 里的日期值；
  * 页面头部（gold 容器之外）出现的前几个日期串；
  * PDF：首页前 600 字 + 元数据（creationDate）。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import corpus_lib as L  # noqa: E402

from bs4 import BeautifulSoup  # noqa: E402

DATE_RE = re.compile(r"(20\d{2})\s*[-/年.]\s*(\d{1,2})\s*[-/月.]\s*(\d{1,2})")


def main() -> int:
    manifest = L.load_manifest()
    out = {}
    for d in manifest["docs"]:
        if not d.get("snapshot"):
            continue
        did = d["id"]
        p = L.ROOT / d["snapshot"]
        if p.suffix == ".pdf":
            import pymupdf
            doc = pymupdf.open(str(p))
            head = (doc[0].get_text("text") or "")[:600]
            meta = {k: v for k, v in (doc.metadata or {}).items() if k in ("title", "creationDate", "modDate", "author")}
            doc.close()
            print("\n=== %s [PDF] meta=%s" % (did, meta))
            print("   head: %s" % re.sub(r"\s+", " ", head)[:400])
            out[did] = {"meta": meta, "head": re.sub(r"\s+", " ", head)[:300]}
            continue
        html = L.snapshot_text(d)
        soup = BeautifulSoup(html, "lxml")
        ev = {}
        for tag in soup.find_all("meta"):
            key = (tag.get("property") or tag.get("name") or tag.get("itemprop") or "").lower()
            val = (tag.get("content") or "").strip()
            if val and re.search(r"(date|time|publish)", key):
                ev.setdefault(key, val[:40])
        for t in soup.find_all("time")[:3]:
            ev.setdefault("time_tag", (t.get("datetime") or t.get_text(" ", strip=True))[:40])
        for s in soup.find_all("script", attrs={"type": re.compile("ld\\+json", re.I)})[:2]:
            m = re.search(r'"(datePublished|dateModified|uploadDate)"\s*:\s*"([^"]+)"', s.get_text() or "")
            if m:
                ev.setdefault("jsonld_" + m.group(1), m.group(2)[:40])
        # 页面顶部（含 chrome）的日期串
        for t in soup.find_all(["script", "style", "noscript"]):
            t.decompose()
        top = re.sub(r"\s+", " ", (soup.body or soup).get_text(" ", strip=True))[:3000]
        ev["top_date_strings"] = [m.group(0) for m in DATE_RE.finditer(top)][:5]
        print("\n=== %-26s %s | title=%s" % (did, d["stratum"], (soup.title.get_text(strip=True)[:60] if soup.title else "")))
        for k, v in ev.items():
            print("    %-22s %s" % (k, v))
        out[did] = ev
    (L.RECORDS / "stage_d_date_evidence.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\nwrote %s" % (L.RECORDS / "stage_d_date_evidence.json"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
