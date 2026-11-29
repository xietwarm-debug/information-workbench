"""
inspect_snapshots.py — 纯本地分析（不发网络请求）。

用途：
  * 看每个 snapshot 的"静态可见文本长度 / 表格数 / title / lang"，用于判定页面类型（S7 是否真是 JS 空壳）；
  * 列出页面里的候选详情页链接，供人工挑选语料（避免瞎猜 URL 造成无谓请求）。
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


def visible_text(html: str) -> str:
    soup = BeautifulSoup(html, "lxml")
    for t in soup.find_all(DROP):
        t.decompose()
    body = soup.find("body") or soup
    return re.sub(r"\n{3,}", "\n\n", body.get_text("\n", strip=True))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--links", default="", help="只看某 id 的链接")
    ap.add_argument("--filter", default="", help="链接正则过滤")
    ap.add_argument("--limit", type=int, default=40)
    args = ap.parse_args()

    m = L.load_manifest()
    for d in m["docs"]:
        if not d.get("sha256"):
            continue
        if args.links and d["id"] != args.links:
            continue
        if not d["snapshot"].endswith((".html", ".xml")):
            continue
        html = L.snapshot_text(d)
        if args.links:
            soup = BeautifulSoup(html, "lxml")
            pat = re.compile(args.filter) if args.filter else None
            seen, out = set(), []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if href.startswith(("#", "javascript:", "mailto:")):
                    continue
                txt = a.get_text(" ", strip=True)[:60]
                if pat and not pat.search(href):
                    continue
                if href in seen:
                    continue
                seen.add(href)
                out.append((href, txt))
            for href, txt in out[:args.limit]:
                print("  %-95s | %s" % (href[:95], txt))
            continue
        title = BeautifulSoup(html, "lxml").title
        lang = re.search(r'<html[^>]+lang="([^"]+)"', html, re.I)
        vt = visible_text(html)
        tables = html.lower().count("<table")
        print("%-28s bytes=%-8d vis_text=%-7d tables=%-3d lang=%-6s title=%s"
              % (d["id"], d["bytes"], len(vt), tables,
                 (lang.group(1) if lang else "?"), (title.get_text(strip=True)[:60] if title else "")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
