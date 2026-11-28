#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
v41_repair_provenance.py —— 修复"主动搜索结果导入"文章的溯源字段（v0.4.1 审计修复）

背景
----
`articles.discovery_method='EVENT_SEARCH'` 的历史文章由早期主动搜索流水线导入，
当时没有写入 v0.4.1 新增的溯源列，导致"搜索 → 结果 → 查询 → 任务 → 文章"链路断裂：

  · search_result_id   ：有列但全为 NULL（无法回答"这篇文章来自哪条搜索结果"）
  · search_provider    ：全为 NULL
  · published_at       ：全为 NULL，而且没有任何字段说明"为什么是 NULL"
  · published_at_source：全为 NULL

修复原则（**宁可显式标注，不许编造**）
------------------------------------
1) 能从数据库里推断的，按证据强弱分级回填，并在 evidence 里记录匹配方式：
     a. search_results.article_id == articles.article_id   （入库时写的反向指针，最强）
     b. search_results.url == articles.original_url       （精确 URL）
     c. search_results.canonical_url == articles.canonical_url（规范化 URL）
2) 推断不出来的：
     · search_result_id 保持 NULL，`pipeline_state_note` 写 `LEGACY_NO_LINK`；
     · published_at 保持 NULL，`published_at_source='UNKNOWN'`，`published_at_note`
       写明"历史导入未记录发布时间；无法从现有数据恢复（v0.4.1 修复记录）"。
3) `search_discovered_at` 为空时用 `articles.collected_at` 回填，但必须在
   `published_at_note` 里写明"collected_at 不是发布时间"——
   发现时间 ≠ 发布时间，这条不能含糊。
4) 幂等：只写空列（`IS NULL OR =''`），重复运行不会覆盖已有非空值。

用法
----
    python -X utf8 scripts/v41_repair_provenance.py            # 真实写入
    python -X utf8 scripts/v41_repair_provenance.py --dry-run   # 只算不写
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "data" / "runtime" / "workbench.db"
DEFAULT_OUT = ROOT / "evidence" / "v0.4.1" / "provenance_repair.json"

METHOD = "EVENT_SEARCH"
VERSION_NOTE = "v0.4.1 修复记录"

# 发布时间无法恢复时的固定说明（任务书要求的原文）
NOTE_NO_PUBLISH_TIME = "历史导入未记录发布时间；无法从现有数据恢复（v0.4.1 修复记录）"
# search_discovered_at 由 collected_at 回填时必须追加的说明
NOTE_DISCOVERED_FROM_COLLECTED = "search_discovered_at 取自 collected_at，collected_at 不是发布时间"
LEGACY_NO_LINK = "LEGACY_NO_LINK"

REQUIRED_COLUMNS = (
    "search_result_id", "search_provider", "search_discovered_at",
    "published_at_source", "published_at_note", "acquisition_pipeline_state",
    "pipeline_state_note", "search_task_id", "search_query_id", "discovery_method",
)


# ---------------------------------------------------------------- 工具
def _canonicalize(url: str) -> str:
    """与 app/research/ingest.canonicalize 保持一致的规范化（脚本自带一份，避免重依赖）"""
    try:
        p = urlparse(url)
        host = p.netloc.lower()
        path = re.sub(r"/+$", "", p.path or "/")
        q = [x for x in (p.query or "").split("&")
             if x and not x.lower().startswith(("utm_", "gclid", "fbclid", "ref=", "spm="))]
        scheme = "https" if p.scheme in ("http", "https") else p.scheme
        return "%s://%s%s%s" % (scheme, host, path, ("?" + "&".join(q)) if q else "")
    except Exception:  # noqa: BLE001
        return url


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _blank(v) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def _trunc(v: str, n: int) -> str:
    return v if len(v) <= n else v[:n]


def _merge_note(old: str | None, add: str, limit: int = 200) -> str:
    """在既有说明后追加一句（不重复追加，幂等）"""
    old = (old or "").strip()
    if add in old:
        return _trunc(old, limit)
    return _trunc((old + "；" + add).strip("；"), limit) if old else _trunc(add, limit)


# ---------------------------------------------------------------- 主体
def main() -> int:
    ap = argparse.ArgumentParser(description="v0.4.1 溯源字段修复")
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--dry-run", action="store_true", help="只计算不写库")
    args = ap.parse_args()

    db_path = Path(args.db)
    out_path = Path(args.out)
    if not db_path.exists():
        print("[FATAL] 数据库不存在：%s" % db_path)
        return 2

    con = sqlite3.connect(str(db_path), timeout=30)
    con.row_factory = sqlite3.Row
    con.isolation_level = None          # 手动管理事务
    started_at = _now()

    cols = {r[1] for r in con.execute("PRAGMA table_info(articles)")}
    missing = [c for c in REQUIRED_COLUMNS if c not in cols]
    if missing:
        print("[FATAL] articles 缺少 v0.4.1 列：%s（请先跑迁移 0008_v041）" % missing)
        con.close()
        return 3

    # ---------------- 1) 目标文章
    arts = [dict(r) for r in con.execute(
        "SELECT article_id, original_url, canonical_url, search_task_id, search_query_id, "
        "       search_provider, search_result_id, search_discovered_at, published_at, "
        "       published_at_source, published_at_note, pipeline_state_note, collected_at "
        "FROM articles WHERE discovery_method = ? ORDER BY article_id", (METHOD,))]
    total_scope = len(arts)

    # ---------------- 2) 搜索结果索引
    by_aid: dict[int, list[dict]] = {}
    by_url: dict[str, list[dict]] = {}
    by_canon: dict[str, list[dict]] = {}
    for r in con.execute(
            "SELECT result_id, task_id, query_id, url, canonical_url, provider, "
            "       published_at, article_id, rank FROM search_results"):
        s = dict(r)
        if s.get("article_id") is not None:
            by_aid.setdefault(int(s["article_id"]), []).append(s)
        if s.get("url"):
            by_url.setdefault(s["url"], []).append(s)
        if s.get("canonical_url"):
            by_canon.setdefault(s["canonical_url"], []).append(s)

    # ---------------- 3) 逐篇计算修复计划
    plans: list[dict] = []
    field_stat: dict[str, Counter] = {
        f: Counter() for f in ("search_result_id", "search_provider",
                               "search_discovered_at", "published_at_source",
                               "published_at_note", "pipeline_state_note")}
    match_methods = Counter()
    provider_sources = Counter()
    query_provider_reasons = Counter()
    no_link_reasons = Counter()
    unfixable = {"search_result_id": Counter(), "search_provider": Counter(),
                 "published_at": Counter(), "search_discovered_at": Counter()}
    pub_candidates_not_applied = 0
    legacy_query_id_is_result_id = 0

    for a in arts:
        aid = int(a["article_id"])
        upd: dict[str, str] = {}
        reasons: dict[str, str] = {}
        plan = {"article_id": aid, "url": a["original_url"], "changes": upd,
                "reasons": reasons}

        # ---- 3.1 找对应 search_result（分级匹配，记录匹配方式）
        cands: list[dict] = []
        method = None
        if aid in by_aid:
            cands, method = by_aid[aid], "RESULT_ARTICLE_ID"
        if not cands and a["original_url"] and a["original_url"] in by_url:
            cands, method = by_url[a["original_url"]], "URL_EXACT"
        if not cands and a["canonical_url"] and a["canonical_url"] in by_canon:
            cands, method = by_canon[a["canonical_url"]], "CANONICAL_EXACT"
        if not cands and a["original_url"]:
            # 用规范化 URL 再试一次（http/https、尾斜杠、tracking 参数差异）
            c = _canonicalize(a["original_url"])
            if c in by_canon:
                cands, method = by_canon[c], "URL_NORMALIZED"

        chosen = None
        if cands:
            uniq = {s["result_id"] for s in cands}
            same_task = [s for s in cands if s["task_id"] == a["search_task_id"]]
            pool = same_task or cands
            pool = sorted(pool, key=lambda s: (s.get("rank") or 0, s["result_id"]))
            chosen = pool[0]
            match_methods[method] += 1
            plan["match_method"] = method
            plan["candidate_results"] = len(uniq)
            if len(uniq) > 1:
                plan["ambiguous"] = True
        else:
            match_methods["NO_MATCH"] += 1
            plan["match_method"] = None

        # ---- 3.2 search_result_id
        if not _blank(a["search_result_id"]):
            field_stat["search_result_id"]["already_present"] += 1
        elif chosen is not None:
            upd["search_result_id"] = chosen["result_id"]
            field_stat["search_result_id"]["filled"] += 1
        else:
            field_stat["search_result_id"]["unfixable"] += 1
            no_link_reasons["NO_SEARCH_RESULT_MATCH"] += 1
            unfixable["search_result_id"]["NO_SEARCH_RESULT_MATCH"] += 1
            reasons["search_result_id"] = "NO_SEARCH_RESULT_MATCH"
            # 显式标记，不留空白让人误解为"还没修"
            if _blank(a["pipeline_state_note"]):
                upd["pipeline_state_note"] = (
                    LEGACY_NO_LINK + "：search_results 中无 article_id/url/canonical_url 命中"
                    "（%s）" % VERSION_NOTE)
                field_stat["pipeline_state_note"]["filled"] += 1
            elif LEGACY_NO_LINK not in (a["pipeline_state_note"] or ""):
                upd["pipeline_state_note"] = _trunc(
                    LEGACY_NO_LINK + "：" + (a["pipeline_state_note"] or ""), 300)
                field_stat["pipeline_state_note"]["filled"] += 1
            else:
                field_stat["pipeline_state_note"]["already_present"] += 1

        # ---- 3.3 search_provider：优先 search_results.provider，退而 search_queries.provider
        # 先按任务书要求，用 search_query_id 去 search_queries 找 provider，并记录这一路是否走得通
        qid = (a["search_query_id"] or "").strip()
        qrow = None
        if qid:
            qrow = con.execute("SELECT provider FROM search_queries WHERE query_id = ?",
                               (qid,)).fetchone()
        query_provider = None
        if qrow is None:
            if not qid:
                qcls = "NO_QUERY_ID"
            elif re.match(r"^SR[0-9a-f]{8,}$", qid):
                qcls = "NOT_FOUND_LEGACY_VALUE_IS_RESULT_ID"
                legacy_query_id_is_result_id += 1
            else:
                qcls = "NOT_FOUND"
        elif _blank(qrow[0]):
            qcls = "FOUND_PROVIDER_NULL"
        else:
            qcls = "FOUND_WITH_PROVIDER"
            query_provider = qrow[0]
        query_provider_reasons[qcls] += 1
        plan["search_queries_lookup"] = qcls

        if not _blank(a["search_provider"]):
            field_stat["search_provider"]["already_present"] += 1
        else:
            prov, src = None, None
            if chosen is not None and not _blank(chosen.get("provider")):
                prov, src = chosen["provider"], "search_results.provider"
            elif query_provider:
                prov, src = query_provider, "search_queries.provider"
            if prov:
                upd["search_provider"] = prov
                provider_sources[src] += 1
                field_stat["search_provider"]["filled"] += 1
            else:
                field_stat["search_provider"]["unfixable"] += 1
                if chosen is not None:
                    unfixable["search_provider"]["RESULT_PROVIDER_NULL"] += 1
                    reasons["search_provider"] = "RESULT_PROVIDER_NULL"
                else:
                    unfixable["search_provider"]["NO_LINK_AND_NO_QUERY_PROVIDER"] += 1
                    reasons["search_provider"] = "NO_LINK_AND_NO_QUERY_PROVIDER"

        # ---- 3.4 search_discovered_at：空则用 collected_at，并在 published_at_note 说明
        backfilled_discovered = False
        if not _blank(a["search_discovered_at"]):
            field_stat["search_discovered_at"]["already_present"] += 1
        elif not _blank(a["collected_at"]):
            upd["search_discovered_at"] = a["collected_at"]
            backfilled_discovered = True
            field_stat["search_discovered_at"]["filled"] += 1
        else:
            field_stat["search_discovered_at"]["unfixable"] += 1
            unfixable["search_discovered_at"]["NO_COLLECTED_AT"] += 1
            reasons["search_discovered_at"] = "NO_COLLECTED_AT"

        # ---- 3.5 published_at：不推断（historical import 没有发布时间记录）
        #     有 24 篇的搜索结果里带 provider 给的 published_at，但那不是文章页面的发布
        #     时间元数据，不能当成"文章的发布时间"回填；只统计在案，供后续单独决策。
        has_candidate = bool(chosen and not _blank(chosen.get("published_at")))
        if has_candidate:
            pub_candidates_not_applied += 1
        if _blank(a["published_at"]):
            unfixable["published_at"]["HISTORICAL_IMPORT_NO_PUBLISH_TIME"] += 1
            reasons["published_at"] = "HISTORICAL_IMPORT_NO_PUBLISH_TIME"
            if _blank(a["published_at_source"]):
                upd["published_at_source"] = "UNKNOWN"
                field_stat["published_at_source"]["filled"] += 1
            else:
                field_stat["published_at_source"]["already_present"] += 1
            # 说明文本：必须写清"没有发布时间"，并在回填 discovered_at 时点明两者不是一回事
            note = NOTE_NO_PUBLISH_TIME
            if backfilled_discovered:
                note = note + "；" + NOTE_DISCOVERED_FROM_COLLECTED
            if _blank(a["published_at_note"]):
                upd["published_at_note"] = _trunc(note, 200)
                field_stat["published_at_note"]["filled"] += 1
            elif backfilled_discovered and NOTE_DISCOVERED_FROM_COLLECTED not in a["published_at_note"]:
                # 只补"collected_at 不是发布时间"这一句，不改写别人已经写好的说明
                merged = _merge_note(a["published_at_note"], NOTE_DISCOVERED_FROM_COLLECTED)
                upd["published_at_note"] = merged
                field_stat["published_at_note"]["filled"] += 1
            else:
                field_stat["published_at_note"]["already_present"] += 1
        else:
            # 已经有发布时间的历史记录：不动它，也不假造来源
            field_stat["published_at_source"]["already_present"] += 1
            field_stat["published_at_note"]["already_present"] += 1
            reasons["published_at"] = "ALREADY_PRESENT"

        plan["published_at_candidate_in_result"] = has_candidate
        plans.append(plan)

    to_write = [p for p in plans if p["changes"]]
    already_complete = [p for p in plans if not p["changes"]]

    # ---------------- 4) 写库（单事务，幂等）
    applied = 0
    if not args.dry_run and to_write:
        con.execute("BEGIN IMMEDIATE")
        try:
            for p in to_write:
                wrote = []
                for col, val in p["changes"].items():
                    # 幂等闸：只有空列才写
                    if col in ("search_discovered_at",):
                        guard = "%s IS NULL" % col
                    else:
                        guard = "(%s IS NULL OR TRIM(%s) = '')" % (col, col)
                    cur = con.execute(
                        "UPDATE articles SET %s = ? WHERE article_id = ? AND %s"
                        % (col, guard), (val, p["article_id"]))
                    if cur.rowcount:
                        wrote.append(col)
                    else:
                        p.setdefault("skipped_existing", []).append(col)
                if wrote:
                    applied += 1
                    p["applied_fields"] = wrote
            con.execute("COMMIT")
        except Exception as e:  # noqa: BLE001
            con.execute("ROLLBACK")
            print("[FATAL] 写库失败，已回滚：%s" % e)
            con.close()
            return 4

    # ---------------- 5) 校验（重新读库）
    def count(sql: str) -> int:
        return int(con.execute(sql).fetchone()[0])

    after = {
        "articles_total": count("SELECT COUNT(*) FROM articles WHERE discovery_method='%s'" % METHOD),
        "with_search_result_id": count(
            "SELECT COUNT(*) FROM articles WHERE discovery_method='%s' "
            "AND search_result_id IS NOT NULL AND TRIM(search_result_id)<>''" % METHOD),
        "with_search_provider": count(
            "SELECT COUNT(*) FROM articles WHERE discovery_method='%s' "
            "AND search_provider IS NOT NULL AND TRIM(search_provider)<>''" % METHOD),
        "with_search_discovered_at": count(
            "SELECT COUNT(*) FROM articles WHERE discovery_method='%s' "
            "AND search_discovered_at IS NOT NULL" % METHOD),
        "with_published_at": count(
            "SELECT COUNT(*) FROM articles WHERE discovery_method='%s' "
            "AND published_at IS NOT NULL" % METHOD),
        "with_published_at_source": count(
            "SELECT COUNT(*) FROM articles WHERE discovery_method='%s' "
            "AND published_at_source IS NOT NULL AND TRIM(published_at_source)<>''" % METHOD),
        "with_published_at_note": count(
            "SELECT COUNT(*) FROM articles WHERE discovery_method='%s' "
            "AND published_at_note IS NOT NULL AND TRIM(published_at_note)<>''" % METHOD),
        "marked_legacy_no_link": count(
            "SELECT COUNT(*) FROM articles WHERE discovery_method='%s' "
            "AND COALESCE(pipeline_state_note,'') LIKE '%%LEGACY_NO_LINK%%'" % METHOD),
        "still_missing_result_id": count(
            "SELECT COUNT(*) FROM articles WHERE discovery_method='%s' "
            "AND (search_result_id IS NULL OR TRIM(search_result_id)='')" % METHOD),
    }

    # 全部 EVENT_SEARCH 文章的 search_result_id 是否真能在 search_results 中找到（防写入错值）
    orphan = count("""
        SELECT COUNT(*) FROM articles a WHERE a.discovery_method='%s'
          AND a.search_result_id IS NOT NULL AND a.search_result_id<>''
          AND NOT EXISTS (SELECT 1 FROM search_results s
                          WHERE s.result_id = a.search_result_id)""" % METHOD)
    # 交叉校验：article_id → result_id 的反向指针与回填值是否一致
    cross = count("""
        SELECT COUNT(*) FROM articles a JOIN search_results s
               ON s.article_id = a.article_id
        WHERE a.discovery_method='%s' AND a.search_result_id = s.result_id""" % METHOD)

    run_entry = {
        "run_at": started_at.isoformat() + "Z",
        "dry_run": bool(args.dry_run),
        "total_articles": total_scope,
        "articles_needing_repair": len(to_write),
        "articles_already_complete": len(already_complete),
        "articles_written": applied,
        "fields": {f: dict(c) for f, c in field_stat.items()},
        "matchers": dict(match_methods),
        "provider_sources": dict(provider_sources),
        "search_queries_lookup": dict(query_provider_reasons),
    }
    # 历史运行记录（幂等验证也留痕：第二次跑应是 0 变更）
    history: list[dict] = []
    if out_path.exists():
        try:
            prev = json.loads(out_path.read_text(encoding="utf-8"))
            if isinstance(prev.get("runs"), list):
                history = prev["runs"]
            elif prev.get("fields"):
                history = [{
                    "run_at": prev.get("generated_at"), "dry_run": prev.get("dry_run"),
                    "total_articles": prev.get("total_articles"),
                    "articles_needing_repair": prev.get("articles_needing_repair"),
                    "articles_already_complete": prev.get("articles_already_complete"),
                    "articles_written": prev.get("articles_written"),
                    "fields": prev.get("fields"), "matchers": prev.get("matchers"),
                    "provider_sources": prev.get("provider_sources"),
                    "search_queries_lookup": prev.get("search_queries_lookup"),
                    "backfilled_from_previous_file": True,
                }]
        except Exception:  # noqa: BLE001
            history = []
    if not args.dry_run:
        history = history + [run_entry]
    # 本次交付真正修了多少：取历史里写入最多的那一次，避免"幂等复跑 0 变更"看起来像没修
    biggest = max(history, key=lambda r: r.get("articles_written") or 0) if history else None
    repair_summary = ({
        "run_at": biggest.get("run_at"),
        "articles_written": biggest.get("articles_written"),
        "fields_filled": {k: v.get("filled") for k, v in (biggest.get("fields") or {}).items()
                          if v.get("filled")},
        "matchers": biggest.get("matchers"),
        "provider_sources": biggest.get("provider_sources"),
        "explain": "runs[] 是逐次运行记录；本次幂等复跑 0 变更属预期（只写空列）。",
    } if biggest else None)

    # 抽样（给审计的人一眼能看到修成了什么样）
    samples = [dict(r) for r in con.execute(
        "SELECT article_id, original_url, search_task_id, search_query_id, search_provider, "
        "       search_result_id, published_at, published_at_source, published_at_note "
        "FROM articles WHERE discovery_method = ? ORDER BY article_id LIMIT 5", (METHOD,))]
    # 链路可追性抽样：article → search_result → search_query → task 是否首尾相接
    trail = con.execute(
        "SELECT a.article_id, a.search_result_id, s.query_id, s.provider, "
        "       COALESCE(q.task_id, s.task_id) AS task_id "
        "FROM articles a JOIN search_results s ON s.result_id = a.search_result_id "
        "LEFT JOIN search_queries q ON q.query_id = s.query_id "
        "WHERE a.discovery_method = ? ORDER BY a.article_id LIMIT 1", (METHOD,)).fetchone()

    report = {
        "generated_at": started_at.isoformat() + "Z",
        "script": "scripts/v41_repair_provenance.py",
        "version": "v0.4.1",
        "dry_run": bool(args.dry_run),
        "db": str(db_path),
        "scope": "articles.discovery_method='EVENT_SEARCH'",
        "total_articles": total_scope,
        "articles_needing_repair": len(to_write),
        "articles_already_complete": len(already_complete),
        "articles_written": applied,
        "fields": run_entry["fields"],
        "matchers": run_entry["matchers"],
        "provider_sources": run_entry["provider_sources"],
        "search_queries_lookup": run_entry["search_queries_lookup"],
        "no_link_reasons": dict(no_link_reasons),
        "unfixable": {k: {"count": sum(v.values()), "reasons": dict(v)}
                      for k, v in unfixable.items()},
        "legacy_note": {
            "search_query_id_holds_result_id": legacy_query_id_is_result_id,
            "explain": ("旧流水线把 search_results.result_id 写进了 articles.search_query_id，"
                        "因此用 search_query_id 查 search_queries 查不到（provider 只能从 "
                        "search_results.provider 取）。按任务书要求保留原值，不做改写。"),
        },
        "published_at_decision": {
            "applied": 0,
            "search_results_had_candidate_date": pub_candidates_not_applied,
            "explain": ("published_at 保持 NULL：搜索结果里的 published_at 是检索服务给的线索，"
                        "不是文章页面的发布时间元数据；按“不许编造”原则不回填，"
                        "统一标记 published_at_source='UNKNOWN' 并写明原因。"),
        },
        "verification": {**after, "orphan_result_id": orphan,
                         "cross_checked_with_result_article_id": cross},
        "samples": samples,
        "trail_sample": dict(trail) if trail else None,
        "idempotent": "只写空列（IS NULL OR TRIM()=''），重复运行不会覆盖已有非空值",
        "repair_summary": repair_summary,
        "runs": history,
    }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str),
                        encoding="utf-8")
    con.close()

    print("=" * 72)
    print("v0.4.1 溯源修复%s" % ("（dry-run，未写库）" if args.dry_run else ""))
    print("=" * 72)
    print("范围: discovery_method='EVENT_SEARCH'  总数: %d" % total_scope)
    print("需要修复: %d   已完整(无需改动): %d   实际写入文章: %d"
          % (report["articles_needing_repair"], len(already_complete), applied))
    for f, c in field_stat.items():
        print("  %-24s 本次填充=%-4d 已存在=%-4d 无法修复=%d"
              % (f, c.get("filled", 0), c.get("already_present", 0), c.get("unfixable", 0)))
    print("匹配方式:", dict(match_methods) or "{}")
    print("provider 来源:", dict(provider_sources) or "{}")
    print("search_queries 查 provider 的结果分类:", dict(query_provider_reasons) or "{}")
    for f, v in unfixable.items():
        if sum(v.values()):
            print("无法修复 %-22s %s" % (f, dict(v)))
    print("-" * 72)
    for k, v in after.items():
        print("  %-30s %d" % (k, v))
    print("  %-30s %d" % ("orphan_result_id(应为0)", orphan))
    print("  %-30s %d" % ("cross_check(反指一致)", cross))
    print("-" * 72)
    print("证据文件: %s" % out_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
