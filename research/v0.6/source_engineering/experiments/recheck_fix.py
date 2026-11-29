"""
recheck_fix.py — 复测"修掉 trafilatura YAML 元数据头"这一实现缺陷的效果。

背景（见 _notes/stage_d_extraction_report.md §0 第 6 条）：
    se_v06.html_extract.extract_trafilatura 曾使用
        output_format="txt" + with_metadata=True
    trafilatura 2.4 会把 title/url/hostname/description/... 以 YAML 头写进 txt 正文，
    实测 29/31 篇 HTML 的抽取结果前面都挂了这个头，污染正文与长度统计。

本脚本在同一冻结语料（corpus/snapshots + corpus/gold）上对比：
    A. 旧参数（with_metadata=True）—— 复现缺陷
    B. 新参数（with_metadata=False）—— 当前实现
输出：records/stage_d_trafilatura_fix.json，并打印可用率/完整度差值。

不访问外网：全部读 corpus/snapshots 下的冻结字节。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import trafilatura  # noqa: E402
from trafilatura.settings import use_config  # noqa: E402

CORPUS = ROOT / "corpus"
MANIFEST = CORPUS / "manifest.json"
OUT = ROOT / "records" / "stage_d_trafilatura_fix.json"

NAV_WORDS = (
    "首页", "登录", "注册", "订阅", "分享", "评论", "推荐阅读", "相关阅读", "Copyright",
    "版权所有", "隐私政策", "服务条款", "联系我们", "关于我们", "网站地图", "广告",
    "Sign in", "Sign up", "Log in", "Subscribe", "Newsletter", "Cookie", "Privacy Policy",
    "Terms of Service", "All rights reserved", "Share", "Advertisement", "Skip to content",
    "Read more", "More", "Home", "Menu", "Search",
)


def norm(t: str) -> str:
    return re.sub(r"\s+", " ", t or "").strip()


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[。！？])|(?<=[.!?])\s+", text)
    return [p.strip() for p in parts if p and p.strip()]


def nav_sentence_ratio(text: str) -> float:
    ss = sentences(text)
    if not ss:
        return 1.0
    hit = sum(1 for s in ss if any(w in s for w in NAV_WORDS))
    return hit / len(ss)


def extract(html: str, url: str, with_metadata: bool) -> str:
    cfg = use_config()
    cfg.set("DEFAULT", "EXTRACTION_TIMEOUT", "0")
    return trafilatura.extract(
        html, url=url or None, output_format="txt", include_comments=False,
        include_tables=True, favor_recall=True, config=cfg,
        with_metadata=with_metadata,
    ) or ""


def has_yaml_header(text: str) -> bool:
    head = (text or "").lstrip()
    if not head.startswith("---"):
        return False
    return bool(re.match(r"^---\s*\n[a-z_]+:", head))


def main() -> int:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    docs = manifest["docs"]

    # 与主报告 §1.3 一致：排除 gold 置信度低 / 无单一正文的文档（清单在 stage_d_summary.json）
    excluded: set[str] = set()
    summary_path = ROOT / "records" / "stage_d_summary.json"
    if summary_path.exists():
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        excluded = set(summary.get("corpus", {}).get("excluded_ids") or [])

    rows = []
    for d in docs:
        if d.get("format") != "html":
            continue
        if d["id"] in excluded:
            continue
        stratum = d.get("stratum")
        if stratum == "S9":
            continue                      # 反例层不进准确率分母（与主报告口径一致）
        snap = ROOT / d["snapshot"]
        gold_path = CORPUS / "gold" / ("%s.txt" % d["id"])
        if not snap.exists() or not gold_path.exists():
            continue
        html = snap.read_text(encoding="utf-8", errors="replace")
        gold = norm(gold_path.read_text(encoding="utf-8", errors="replace"))
        if not gold:
            continue

        row = {"id": d["id"], "stratum": stratum, "gold_norm_len": len(gold)}
        for label, wm in (("old", True), ("new", False)):
            raw = extract(html, d.get("url", ""), wm)
            n = norm(raw)
            overshoot = max(0.0, (len(n) - len(gold)) / max(1, len(n)))
            row[label] = {
                "norm_len": len(n),
                "completeness": round(min(1.0, len(n) / len(gold)), 4),
                "precision_proxy": round(1.0 - overshoot, 4),
                "usable": bool(len(n) >= 300 and nav_sentence_ratio(n) <= 0.25),
                "yaml_header": has_yaml_header(raw),
                "yaml_block_chars": (len(raw) - len(re.sub(r"(?s)^---.*?---\s*", "", raw)))
                if has_yaml_header(raw) else 0,
                "head": n[:80],
            }
        rows.append(row)

    def agg(key: str) -> dict:
        vals = [r[key] for r in rows]
        n = len(vals)
        return {
            "n": n,
            "usable_rate": round(sum(1 for v in vals if v["usable"]) / n, 4) if n else 0.0,
            "mean_completeness": round(sum(v["completeness"] for v in vals) / n, 4) if n else 0.0,
            "mean_precision_proxy": round(sum(v["precision_proxy"] for v in vals) / n, 4) if n else 0.0,
            "yaml_header_docs": sum(1 for v in vals if v["yaml_header"]),
            "mean_yaml_block_chars": round(sum(v["yaml_block_chars"] for v in vals) / n, 1) if n else 0.0,
            "mean_norm_len": round(sum(v["norm_len"] for v in vals) / n, 1) if n else 0.0,
        }

    result = {
        "corpus": {"manifest": str(MANIFEST.relative_to(ROOT)), "docs_compared": len(rows),
                   "strata": sorted({r["stratum"] for r in rows})},
        "old_params": {"note": "output_format=txt + with_metadata=True（缺陷版）", **agg("old")},
        "new_params": {"note": "output_format=txt + with_metadata=False（当前实现）", **agg("new")},
        "per_doc": rows,
    }
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"old": result["old_params"], "new": result["new_params"]},
                     ensure_ascii=False, indent=2))
    print("written:", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
