"""
probe_gold.py — 为每个 HTML 文档探测"候选正文容器"，供人工（眼检）挑选 CSS 选择器。

不做判定，只打印证据：
  * 自动推断的最优容器（段落文字最多、链接密度最低）及其 CSS 路径；
  * 前 3 个候选的字符数 / 链接密度 / 首 2 行样本。
人的工作：看样本确实是"正文"而不是导航，再写进 gold_selectors.json。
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

DROP = ("script", "style", "noscript", "svg", "template", "nav", "footer", "header",
        "aside", "form", "iframe", "button", "select", "input")


def css_path(el) -> str:
    """生成尽量短且可复现的 CSS 路径（tag#id 或 tag.class 链）。"""
    parts = []
    cur = el
    while cur is not None and getattr(cur, "name", None) not in (None, "[document]", "html"):
        name = cur.name
        if cur.get("id"):
            parts.append("%s#%s" % (name, cur["id"]))
            break
        cls = cur.get("class") or []
        cls = [c for c in cls if re.match(r"^[A-Za-z_][\w-]*$", c)][:2]
        parts.append(name + ("." + ".".join(cls) if cls else ""))
        cur = cur.parent
        if len(parts) >= 6:
            break
    return " > ".join(reversed(parts))


def link_density(el) -> float:
    txt = len(el.get_text(" ", strip=True))
    if not txt:
        return 1.0
    link = sum(len(a.get_text(" ", strip=True)) for a in el.find_all("a"))
    return round(link / txt, 3)


def text_of(el) -> str:
    lines = [l.strip() for l in el.get_text("\n", strip=True).splitlines()]
    return "\n".join([l for l in lines if l])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", default="")
    ap.add_argument("--top", type=int, default=3)
    args = ap.parse_args()

    m = L.load_manifest()
    for d in m["docs"]:
        if not d.get("snapshot") or not d["snapshot"].endswith(".html"):
            continue
        if args.id and d["id"] != args.id:
            continue
        soup = BeautifulSoup(L.snapshot_text(d), "lxml")
        for t in soup.find_all(DROP):
            t.decompose()
        cands = []
        for el in soup.find_all(["article", "div", "section", "main", "td"]):
            ps = el.find_all("p")
            if len(ps) < 2:
                continue
            chars = sum(len(p.get_text(" ", strip=True)) for p in ps)
            if chars < 200:
                continue
            ld = link_density(el)
            if ld > 0.35:
                continue
            cands.append((chars, ld, el))
        cands.sort(key=lambda x: -x[0] * (1 - x[1]))
        print("\n=== %s  (%s, %s) title=%s" % (d["id"], d["stratum"], d["language"],
                                               (soup.title.get_text(strip=True)[:70] if soup.title else "")))
        if not cands:
            # 退路：整页可见文本（用于 S9 列表页 / JS 空壳）
            body = soup.find("body") or soup
            t = text_of(body)
            print("  [no <p>-dense container] body_text_chars=%d  first=%r" % (len(t), t[:160]))
            continue
        for chars, ld, el in cands[:args.top]:
            t = text_of(el)
            lines = [l for l in t.splitlines() if l][:3]
            print("  cand chars=%6d ld=%.2f  %s" % (len(t), ld, css_path(el)))
            for l in lines:
                print("        | %s" % l[:120])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
