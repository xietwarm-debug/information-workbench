"""
events/export.py —— 事件档案导出为 Obsidian Markdown（§21）

关键约束：**系统更新不得覆盖用户手写的笔记**。
实现方式：Markdown 里用两段受控区域
  <!-- IW:AUTO:BEGIN --> … <!-- IW:AUTO:END -->   由系统重写
  ## 我的笔记 之后的内容                         永不触碰
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

from ..db import session_scope
from ..event_models import UserEventState
from . import dossier as dossier_mod

AUTO_BEGIN = "<!-- IW:AUTO:BEGIN -->"
AUTO_END = "<!-- IW:AUTO:END -->"
NOTE_MARK = "## 我的笔记"

DOMAIN_FOLDER = {
    "人工智能": "人工智能", "半导体与先进制造": "半导体与先进制造",
    "经济金融": "经济金融", "政策法规": "政策法规",
}


def _safe(name: str) -> str:
    s = re.sub(r"[\\/:*?\"<>|\n\r\t]+", "-", name or "未命名").strip("- ")
    return (s or "未命名")[:80]


def _yaml_val(v) -> str:
    if v is None:
        return '""'
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, bool):
        return "true" if v else "false"
    return '"%s"' % str(v).replace('"', "'").replace("\n", " ")


def render_markdown(d: dict) -> str:
    """渲染自动区域（纯函数，便于测试）"""
    lines: list[str] = []
    lines.append("---")
    lines.append("event_id: %s" % _yaml_val(d["event_id"]))
    lines.append("title: %s" % _yaml_val(d["title_zh"]))
    lines.append("domain: %s" % _yaml_val(d.get("primary_domain")))
    lines.append("event_type: %s" % _yaml_val(d.get("event_type")))
    lines.append("status: %s" % _yaml_val(d.get("event_status")))
    lines.append("importance: %s" % _yaml_val(d.get("global_importance")))
    lines.append("occurred_at: %s" % _yaml_val(d.get("occurred_at")))
    lines.append("occurred_precision: %s" % _yaml_val(d.get("occurred_precision")))
    lines.append("first_reported_at: %s" % _yaml_val(d.get("first_reported_at")))
    lines.append("last_material_update_at: %s" % _yaml_val(d.get("last_material_update_at")))
    lines.append("article_count: %s" % _yaml_val(d.get("article_count")))
    lines.append("independent_sources: %s" % _yaml_val(d.get("independent_source_count")))
    lines.append("tags: [%s]" % ", ".join(_safe(t) for t in
                                          (d.get("user", {}).get("tags") or [])))
    lines.append("iw_generated_at: %s" % _yaml_val(datetime.now(timezone.utc).isoformat()))
    lines.append("---")
    lines.append("")
    lines.append(AUTO_BEGIN)
    lines.append("")
    lines.append("# %s" % (d.get("title_zh") or "未命名事件"))
    lines.append("")
    if d.get("summary"):
        lines.append("> %s" % d["summary"].replace("\n", " "))
        lines.append("")
    ov = d.get("overview") or {}
    lines.append("**领域**：%s　**类型**：%s　**状态**：%s　**重要性**：%s"
                 % (ov.get("domain") or "-", ov.get("event_type_label") or "-",
                    ov.get("status") or "-", ov.get("importance") if ov.get("importance")
                    is not None else "-"))
    occ = d.get("occurred_at")
    if occ:
        lines.append("**发生时间**：%s（精度 %s）" % (occ[:10], d.get("occurred_precision")))
    else:
        lines.append("**发生时间**：未知（原始材料未给出可核实日期）")
    if d.get("first_reported_at"):
        lines.append("**首次公开**：%s" % d["first_reported_at"][:10])
    if ov.get("entities"):
        lines.append("**涉及主体**：%s" % "、".join(
            e["name"] for e in ov["entities"][:8]))
    lines.append("")
    lines.append("## 已确认事实")
    facts = [f for f in (d.get("facts") or []) if f["status"] in
             ("DIRECTLY_SUPPORTED", "CORROBORATED")]
    if facts:
        for f in facts:
            refs = " ".join("[[#证据 %s]]" % i for i in (f.get("support_article_ids") or [])[:3])
            lines.append("- %s（%s｜%s）%s" % (f["text"], f.get("claimant") or "-",
                                              f.get("status_label"), (" " + refs) if refs else ""))
    else:
        lines.append("- 暂无达到「直接支持 / 独立佐证」标准的事实主张。")
    lines.append("")
    lines.append("## 最新变化")
    changes = d.get("latest_changes") or []
    if changes:
        for c in changes[:8]:
            lines.append("- %s｜%s（%s）" % ((c.get("at") or "")[:10], c.get("title"),
                                            c.get("type")))
    else:
        lines.append("- 暂无实质进展（重复转载不计入）。")
    lines.append("")
    lines.append("## 事件时间线")
    for t in (d.get("timeline") or [])[:40]:
        tag = {"OCCURRED": "发生", "REPORTED": "报道", "UPDATE": "进展"}.get(t.get("kind"), "")
        backfill = "（历史补采）" if t.get("is_backfill") else ""
        lines.append("- %s ｜ %s ｜ %s%s" % ((t.get("at") or "")[:16], tag,
                                            t.get("title") or "", backfill))
    if not d.get("timeline"):
        lines.append("- 无可用时间节点。")
    lines.append("")
    lines.append("## 不同来源")
    for s_ in (d.get("sources") or [])[:12]:
        lines.append("- **%s**（%s）：%d 篇" % (s_["publisher"],
                                              "、".join(sorted(set(s_["roles"]))),
                                              len(s_["articles"])))
    lines.append("")
    lines.append("## 争议与不确定性")
    if d.get("disputes"):
        for x in d["disputes"]:
            lines.append("- %s（%s）" % (x["text"], x["status_label"]))
    else:
        lines.append("- 暂未发现明确冲突。")
    lines.append("")
    lines.append("## 影响分析")
    imp = d.get("impact") or {}
    lines.append("**已经发生的影响**")
    for x in imp.get("actual") or []:
        lines.append("- %s" % x["text"])
    if not imp.get("actual"):
        lines.append("- 暂无已确认的实际影响。")
    lines.append("")
    lines.append("**推断的潜在影响（非事实）**")
    for x in imp.get("potential") or []:
        lines.append("- %s" % x["text"])
    if not imp.get("potential"):
        lines.append("- 暂无足够证据做影响推断。")
    lines.append("")
    lines.append("## 后续观察")
    for x in (d.get("watch_next") or []):
        lines.append("- %s（%s）" % (x["text"], x.get("kind")))
    if not d.get("watch_next"):
        lines.append("- 暂无已公布的时间节点。")
    lines.append("")
    lines.append("## 证据清单")
    for a in (d.get("articles") or []):
        lines.append("- [%s](%s) ｜ %s ｜ %s ｜ %s" % (
            (a.get("published_at") or "")[:10], a.get("url") or "#",
            a.get("publisher") or "-", a.get("relation_label") or "-",
            (a.get("title_zh") or a.get("title") or "")[:80]))
    if not d.get("articles"):
        lines.append("- 无。")
    lines.append("")
    lines.append("## 关联事件")
    for r in (d.get("relations") or [])[:10]:
        lines.append("- %s（%s，%s）" % (r.get("event_id"), r.get("type"),
                                        r.get("reason") or ""))
    if not d.get("relations"):
        lines.append("- 无。")
    lines.append("")
    lines.append(AUTO_END)
    lines.append("")
    lines.append(NOTE_MARK)
    lines.append("")
    return "\n".join(lines)


def _merge_with_existing(path: Path, auto_block: str) -> str:
    """保留用户手写笔记：只替换 AUTO 区域"""
    if not path.exists():
        return auto_block + "\n（此处由你自由撰写，系统更新不会覆盖。）\n"
    old = path.read_text(encoding="utf-8", errors="replace")
    if AUTO_BEGIN in old and AUTO_END in old:
        # 只替换受控区域：前面（含 frontmatter）与后面（用户笔记）原样保留
        pre = old.split(AUTO_BEGIN)[0]
        post = old.split(AUTO_END, 1)[1]
        return pre + auto_block + post
    if NOTE_MARK in old:
        user_part = old.split(NOTE_MARK, 1)[1]
        return auto_block + NOTE_MARK + user_part
    return auto_block + "\n" + old


def export_event(event_id: str, out_dir: Path, *, dry_run: bool = False) -> dict:
    d = dossier_mod.build_dossier(event_id)
    if not d:
        return {"ok": False, "error": "NOT_FOUND"}
    body = render_markdown(d)
    domain = _safe(d.get("primary_domain") or "其他领域")
    folder = out_dir / "events" / domain
    fname = "%s-%s.md" % (event_id, _safe(d.get("title_zh"))[:60])
    path = folder / fname
    if not dry_run:
        folder.mkdir(parents=True, exist_ok=True)
        final = _merge_with_existing(path, body)
        path.write_text(final, encoding="utf-8")
    return {"ok": True, "event_id": event_id, "path": str(path),
            "chars": len(body), "domain": domain}


def export_events(event_ids: list[str] | None = None, *, out_dir: Path,
                  domain: str | None = None, limit: int = 0) -> dict:
    from ..db import raw_connect
    con = raw_connect()
    try:
        sql = ("SELECT event_id, primary_domain FROM events WHERE COALESCE(merged_into,'')=''")
        params: list = []
        if domain:
            sql += " AND primary_domain = ?"
            params.append(domain)
        sql += " ORDER BY COALESCE(global_importance,0) DESC"
        if limit:
            sql += " LIMIT %d" % int(limit)
        rows = con.execute(sql, params).fetchall()
    finally:
        con.close()
    ids = event_ids or [r[0] for r in rows]
    ok, failed = [], []
    for eid in ids:
        r = export_event(eid, out_dir)
        (ok if r.get("ok") else failed).append(eid if r.get("ok") else
                                               {"event_id": eid, "error": r.get("error")})
    return {"ok": True, "exported": len(ok), "failed": failed, "out_dir": str(out_dir)}
