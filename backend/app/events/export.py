"""
events/export.py —— 事件档案导出为 Obsidian Markdown（§21 & v0.4.2 §7.8）

关键约束：
  1. **系统更新不得覆盖用户手写的笔记**；
  2. 导出必须包含库内 `d.get("user", {}).get("note")` 用户笔记内容；
  3. 当 `out_dir` 为空（如 `None`、`""`、`Path("")`）时，自动回退到
     `settings.obsidian_dir or (settings.data_dir / "exports")`，绝不污染当前工作目录。
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import re

from ..config import settings
from . import dossier as dossier_mod

AUTO_BEGIN = "<!-- IW:AUTO:BEGIN -->"
AUTO_END = "<!-- IW:AUTO:END -->"
NOTE_MARK = "## 我的笔记"
DEFAULT_NOTE_HINT = "（此处由你自由撰写，系统更新不会覆盖。）"

DOMAIN_FOLDER = {
    "人工智能": "人工智能", "半导体与先进制造": "半导体与先进制造",
    "经济金融": "经济金融", "政策法规": "政策法规",
}


def _resolve_out_dir(out_dir: Path | str | None = None) -> Path:
    raw = "" if out_dir is None else str(out_dir).strip()
    if raw and raw != ".":
        return Path(raw)
    obs = (settings.obsidian_dir or "").strip()
    if obs and obs != ".":
        return Path(obs)
    return Path(settings.data_dir) / "exports"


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
    """渲染完整导出 Markdown（含受控自动区域与 `user.note`）"""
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
    lines.append("deduped_materials: %s" % _yaml_val(d.get("deduped_material_count")))
    lines.append("primary_materials: %s" % _yaml_val(d.get("primary_material_count")))
    lines.append("analysis_materials: %s" % _yaml_val(d.get("analysis_material_count")))
    lines.append("unknown_role_materials: %s" % _yaml_val(d.get("unknown_role_material_count")))
    lines.append("independent_organizations: %s" % _yaml_val(d.get("independent_organization_count")))
    lines.append("independent_sources: %s" % _yaml_val(d.get("independent_source_count")))
    lines.append("verified_evidence: %s" % _yaml_val(d.get("verified_evidence_count")))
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
            (a.get("published_at") or "未知日期")[:10], a.get("url") or "#",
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
    user_note = ((d.get("user") or {}).get("note") or "").strip()
    if user_note:
        lines.append(user_note)
        lines.append("")
    return "\n".join(lines)


def _merge_with_existing(path: Path, rendered: str, db_note: str | None = None) -> str:
    """只更新 frontmatter + AUTO 受控区域，永不覆盖文件中用户手写笔记；同时补入库内 `user.note`。"""
    note_clean = (db_note or "").strip()
    if not path.exists():
        if note_clean:
            return rendered if rendered.endswith("\n") else (rendered + "\n")
        return rendered + "\n" + DEFAULT_NOTE_HINT + "\n"

    old = path.read_text(encoding="utf-8", errors="replace")
    # rendered 中包含最新 frontmatter + AUTO_BEGIN ... AUTO_END + NOTE_MARK
    head_until_end = rendered.split(AUTO_END, 1)[0] + AUTO_END

    if AUTO_BEGIN in old and AUTO_END in old:
        post = old.split(AUTO_END, 1)[1]
        if note_clean and note_clean not in post:
            if DEFAULT_NOTE_HINT in post:
                post = post.replace(DEFAULT_NOTE_HINT, note_clean)
            else:
                post = post.rstrip() + "\n\n" + note_clean + "\n"
        return head_until_end + post

    if NOTE_MARK in old:
        user_part = old.split(NOTE_MARK, 1)[1]
        if note_clean and note_clean not in user_part:
            user_part = "\n\n" + note_clean + "\n" + user_part.lstrip("\r\n")
        return head_until_end + "\n\n" + NOTE_MARK + user_part

    return rendered + "\n" + old


def export_event(event_id: str, out_dir: Path | str | None = None, *, dry_run: bool = False) -> dict:
    d = dossier_mod.build_dossier(event_id)
    if not d:
        return {"ok": False, "error": "NOT_FOUND"}
    target_dir = _resolve_out_dir(out_dir)
    body = render_markdown(d)
    domain = _safe(d.get("primary_domain") or "其他领域")
    folder = target_dir / "events" / domain
    fname = "%s-%s.md" % (event_id, _safe(d.get("title_zh"))[:60])
    path = folder / fname
    db_note = (d.get("user") or {}).get("note")
    if not dry_run:
        folder.mkdir(parents=True, exist_ok=True)
        final = _merge_with_existing(path, body, db_note=db_note)
        path.write_text(final, encoding="utf-8")
    return {"ok": True, "event_id": event_id, "path": str(path),
            "out_dir": str(target_dir), "chars": len(body), "domain": domain}


def export_events(event_ids: list[str] | None = None, *, out_dir: Path | str | None = None,
                  domain: str | None = None, limit: int = 0) -> dict:
    from ..db import raw_connect
    target_dir = _resolve_out_dir(out_dir)
    con = raw_connect()
    try:
        sql = "SELECT event_id, primary_domain FROM events WHERE COALESCE(merged_into,'')=''"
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
        r = export_event(eid, target_dir)
        (ok if r.get("ok") else failed).append(eid if r.get("ok") else
                                               {"event_id": eid, "error": r.get("error")})
    return {"ok": True, "exported": len(ok), "failed": failed, "out_dir": str(target_dir)}
