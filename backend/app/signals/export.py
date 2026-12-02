"""
signals/export.py —— 弱信号与定性机会假设导出 Obsidian Markdown（保留用户手写笔记）
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import re

from ..exports import obsidian

AUTO_BEGIN = "<!-- IW:SIGNAL:AUTO:BEGIN -->"
AUTO_END = "<!-- IW:SIGNAL:AUTO:END -->"
NOTE_MARK = "## 我的研判笔记"


def _safe_slug(title: str) -> str:
    s = re.sub(r'[\\/:*?"<>|\r\n]+', "-", (title or "").strip())
    s = re.sub(r"\s+", "-", s).strip("-")
    return s[:48] or "signal"


def export_signal_markdown(detail: dict, out_dir: str | Path | None = None) -> dict:
    base_dir = obsidian.resolve_export_dir(str(out_dir) if out_dir else None) / "signals"
    base_dir.mkdir(parents=True, exist_ok=True)

    sig_id = detail["signal_id"]
    path = base_dir / f"{sig_id}-{_safe_slug(detail.get('title') or sig_id)}.md"

    lines = [
        "---",
        f"signal_id: {sig_id}",
        f'title: "{(detail.get("title") or "").replace(chr(34), chr(39))}"',
        f"domain: {detail.get('domain') or '未分类'}",
        f"state: {detail.get('state')}",
        f"score_total: {detail.get('score_total')}",
        f"confidence: {detail.get('confidence')}",
        f"taxonomy_version: {detail.get('taxonomy_version') or 'unknown'}",
        f"review_status: {detail.get('review_status') or 'unknown'}",
        f"independent_organizations: {detail.get('independent_organization_count')}",
        f"independent_sources: {detail.get('independent_source_count')}",
        f"exported_at: {datetime.now(timezone.utc).isoformat()}",
        "---",
        "",
        AUTO_BEGIN,
        "",
        f"# 弱信号档案：{detail.get('title')}",
        "",
        f"> **认知层级声明**：本档案属于 **v0.5 弱信号与研究假设（`{detail.get('state')}`）**，不等同于已定论事实；请结合下方反向证伪记录审慎研判。",
        "",
        detail.get("review_note") or "",
        "## 1. 核心异动与早期判断",
        f"- **发生了什么变化**：{detail.get('what_changed') or detail.get('summary') or '—'}",
        f"- **为何属于早期信号**：{detail.get('why_early') or '—'}",
        f"- **潜在重要性**：{detail.get('why_important') or '—'}",
        f"- **关键不确定性**：{detail.get('uncertainty_note') or '—'}",
        f"- **综合评分 / 置信度**：`{detail.get('score_total')}` / `{detail.get('confidence')}`（独立信源 `{detail.get('independent_source_count')}` 个，去重材料 `{detail.get('deduped_material_count') or 0}` 份，一手材料 `{detail.get('primary_material_count')}` 份，专业分析 `{detail.get('analysis_material_count') or 0}` 份，角色待核验 `{detail.get('unknown_role_material_count') or 0}` 份）",
        "",
        "## 2. 八维可解释评分",
    ]

    for d in detail.get("dimensions") or []:
        lines.append(
            f"- **{d.get('label')}**：`{round(float(d.get('score') or 0) * 100)}%` —— {d.get('explanation') or ''}"
        )

    lines += ["", "## 3. 支撑材料与引语核验状态"]
    for art in detail.get("linked_articles") or []:
        lines.append(
            f"- **#{art.get('article_id')} {art.get('title_zh') or art.get('title')}**（{art.get('publisher') or '—'}｜{art.get('source_tier') or '—'}｜{art.get('published_at') or '未知'}）"
        )
        if art.get("url"):
            lines.append(f"  - 原文链接：{art['url']}")
        if art.get("quote"):
            label = "逐字核实引语" if art.get("quote_verified") else "待重新核验引语"
            lines.append(f"  - {label}：> “{art['quote']}”")

    lines += ["", "## 4. 反向证伪与边界局限记录"]
    if detail.get("falsification_notes"):
        lines.append(f"- **核查综述**：{detail['falsification_notes']}")
    ces = detail.get("counter_evidences") or []
    if not ces:
        lines.append("- （暂未检出直接反驳证据）")
    else:
        for ce in ces:
            lines.append(f"- **{ce.get('title') or '反例记录'}**（来源：{ce.get('source') or '—'}）：{ce.get('summary')}")

    hyp = detail.get("hypothesis")
    if hyp:
        lines += [
            "",
            "## 5. 定性机会假设框架（不含虚构规模/ROI预测）",
            f"- **假设标题**：{hyp.get('title')}",
            f"- **核心痛点**：{'；'.join(hyp.get('pain_points') or [])}",
            f"- **目标用户**：{'；'.join(hyp.get('target_users') or [])}",
            f"- **现有方案局限**：{'；'.join(hyp.get('existing_solutions') or [])}",
            f"- **关键证据缺口**：{'；'.join(hyp.get('evidence_gaps') or [])}",
            f"- **证伪条件**：{'；'.join(hyp.get('falsification_conditions') or [])}",
            f"- **后续求证问题**：{'；'.join(hyp.get('followup_questions') or [])}",
        ]

    lines += ["", AUTO_END, "", NOTE_MARK, ""]
    auto_block = "\n".join(lines)

    if path.exists():
        old = path.read_text(encoding="utf-8", errors="replace")
        if AUTO_BEGIN in old and AUTO_END in old:
            post = old.split(AUTO_END, 1)[1]
            head = auto_block.split(AUTO_END, 1)[0] + AUTO_END
            path.write_text(head + post, encoding="utf-8")
        elif NOTE_MARK in old:
            user_tail = old.split(NOTE_MARK, 1)[1]
            path.write_text(auto_block + user_tail, encoding="utf-8")
        else:
            path.write_text(auto_block + "\n" + old, encoding="utf-8")
    else:
        user_note = detail.get("user_note") or "（此处可记录个人研判笔记，重复导出不会覆盖。）"
        path.write_text(auto_block + user_note + "\n", encoding="utf-8")

    return {"ok": True, "signal_id": sig_id, "path": str(path)}
