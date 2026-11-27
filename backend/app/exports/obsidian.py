"""
obsidian.py —— Obsidian Markdown 导出

约束（任务书 §18）：
- 每篇文章有稳定文件名（基于 article_id + 标题），重复导出不会生成重复文件；
- 已存在且用户笔记部分不同 → 默认**不覆盖**，返回 conflict 让用户确认；
- 默认只导出摘要与核心事实，不复制全文（版权）；
- frontmatter 用 YAML 安全生成。
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select

from ..db import session_scope
from ..models import Article, ArticleAnalysis, Note, Publisher, UserArticleState
from ..config import settings as app_settings


def _slug(title: str, maxlen: int = 60) -> str:
    t = re.sub(r"[\\/:*?\"<>|\r\n\t]", " ", title or "").strip()
    t = re.sub(r"\s+", "-", t)
    return t[:maxlen] or "untitled"


def _yaml(v) -> str:
    return json.dumps(v, ensure_ascii=False)


def render_markdown(article_id: int, include_content: bool = False,
                    user_note: str | None = None) -> tuple[str, str]:
    """返回 (filename, markdown)"""
    with session_scope() as s:
        a = s.get(Article, article_id)
        if a is None:
            raise ValueError("文章不存在：%s" % article_id)
        an = s.execute(select(ArticleAnalysis).where(ArticleAnalysis.article_id == article_id)
                       .order_by(ArticleAnalysis.analyzed_at.desc()).limit(1)).scalars().first()
        pub = s.get(Publisher, a.pub_id) if a.pub_id else None
        st = s.get(UserArticleState, article_id)
        note = user_note
        if note is None:
            n = s.execute(select(Note).where(Note.article_id == article_id)
                          .order_by(Note.updated_at.desc()).limit(1)).scalars().first()
            note = n.content if n else ""
        title = a.title_zh or a.original_title or "未命名"
        fname = "%s_%s.md" % (a.article_id, _slug(title))
        fm = {
            "article_id": a.article_id,
            "title": a.original_title,
            "title_zh": a.title_zh,
            "publisher": pub.name if pub else None,
            "pub_id": a.pub_id,
            "source_tier": a.source_tier,
            "domain": a.primary_domain,
            "content_type": a.content_type,
            "language": a.original_language,
            "published_at": a.published_at.isoformat() if a.published_at else None,
            "collected_at": a.collected_at.isoformat() if a.collected_at else None,
            "importance_score": an.importance_score if an else None,
            "tags": (st.tags if st and st.tags else []) + ([a.primary_domain] if a.primary_domain else []),
            "source_url": a.original_url,
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "model": an.model if an else None,
            "prompt_version": an.prompt_version if an else None,
        }
        lines = ["---"]
        for k, v in fm.items():
            if v is None:
                continue
            lines.append("%s: %s" % (k, _yaml(v) if isinstance(v, (list, dict)) else v
                                     if not isinstance(v, str) else _yaml(v)))
        lines.append("---")
        lines.append("")
        lines.append("# %s" % title)
        lines.append("")
        if a.title_zh and a.original_title and a.title_zh != a.original_title:
            lines.append("> 原始标题：%s" % a.original_title)
            lines.append("")
        lines.append("**来源**：%s ｜ **等级**：%s ｜ **发布**：%s ｜ [原文](%s)"
                     % (pub.name if pub else "未知", a.source_tier or "-",
                        a.published_at.strftime("%Y-%m-%d") if a.published_at else "未知",
                        a.original_url))
        lines.append("")
        if an is not None:
            if an.summary_one_line:
                lines.append("## 一句话摘要")
                lines.append(an.summary_one_line)
                lines.append("")
            if an.key_facts:
                lines.append("## 核心事实")
                for f in an.key_facts:
                    lines.append("- %s" % f)
                lines.append("")
            if an.key_numbers:
                lines.append("## 关键数字")
                for f in an.key_numbers:
                    lines.append("- %s" % f)
                lines.append("")
            if an.why_matters:
                lines.append("## 为什么值得关注")
                lines.append(an.why_matters)
                lines.append("")
            if an.potential_impact:
                lines.append("## 潜在影响（推断）")
                lines.append(an.potential_impact)
                lines.append("")
            if an.uncertainties:
                lines.append("## 尚不确定")
                lines.append(an.uncertainties)
                lines.append("")
            if an.importance_score is not None:
                lines.append("## 重要性")
                lines.append("评分 **%s**（%s）" % (an.importance_score, an.score_reason or ""))
                lines.append("")
        elif a.summary_zh:
            lines.append("## 摘要")
            lines.append(a.summary_zh)
            lines.append("")
        if include_content and a.clean_content:
            lines.append("## 正文摘录")
            lines.append(a.clean_content[:4000])
            lines.append("")
        lines.append("## 我的笔记")
        lines.append(note or "_（待补充）_")
        lines.append("")
    return fname, "\n".join(lines)


def export_articles(article_ids: list[int] | None = None, out_dir: str | None = None,
                    include_content: bool = False, overwrite: bool = False,
                    starred_only: bool = False, limit: int = 200) -> dict:
    target = Path(out_dir or app_settings.obsidian_dir or
                  (app_settings.data_dir / "exports"))
    target.mkdir(parents=True, exist_ok=True)
    ids = list(article_ids or [])
    if starred_only and not ids:
        with session_scope() as s:
            ids = [r.article_id for r in s.execute(
                select(UserArticleState).where(UserArticleState.starred.is_(True))
                .limit(limit)).scalars()]
    if not ids:
        with session_scope() as s:
            ids = [r.article_id for r in s.execute(
                select(Article).where(Article.duplicate_of.is_(None))
                .order_by(Article.published_at.desc().nullslast()).limit(limit)).scalars()]
    written, skipped, conflicts = [], [], []
    for aid in ids:
        try:
            fname, md = render_markdown(aid, include_content=include_content)
        except ValueError:
            skipped.append({"article_id": aid, "reason": "not_found"})
            continue
        p = target / fname
        if p.exists() and not overwrite:
            conflicts.append({"article_id": aid, "file": str(p),
                              "reason": "文件已存在（不覆盖个人笔记）"})
            continue
        p.write_text(md, encoding="utf-8")
        written.append(str(p))
        with session_scope() as s:
            n = s.execute(select(Note).where(Note.article_id == aid)).scalars().first()
            if n is None:
                n = Note(article_id=aid)
                s.add(n)
            n.archived_to = str(p)
            n.exported_at = datetime.now(timezone.utc)
    return {"dir": str(target), "written": len(written), "skipped": skipped,
            "conflicts": conflicts, "files": written[:50]}


def export_brief_markdown(brief: dict, out_dir: str | None = None) -> dict:
    target = Path(out_dir or app_settings.obsidian_dir or (app_settings.data_dir / "exports"))
    target.mkdir(parents=True, exist_ok=True)
    day = brief["brief_date"]
    p = target / ("brief_%s.md" % day)
    lines = ["---", 'brief_date: "%s"' % day,
             'ai_status: "%s"' % brief.get("ai_status"),
             "---", "", "# 每日情报简报 %s" % day, ""]
    if brief.get("narrative_zh"):
        lines += ["## 总体观察", brief["narrative_zh"], ""]
    lines.append("## 今日最重要的变化")
    for i in brief.get("top_changes") or []:
        lines.append("- **%s**（%s，%s，分 %s）— [原文](%s)"
                     % (i.get("title_zh") or i.get("title"), i.get("publisher"),
                        i.get("domain"), i.get("score"), i.get("url")))
    lines.append("")
    for dom, items in (brief.get("domain_updates") or {}).items():
        lines.append("## %s" % dom)
        for i in items:
            lines.append("- %s（%s）" % (i.get("title_zh") or i.get("title"), i.get("publisher")))
        lines.append("")
    p.write_text("\n".join(lines), encoding="utf-8")
    return {"file": str(p)}
