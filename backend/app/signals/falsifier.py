"""
signals/falsifier.py —— 弱信号反向验证与主动证伪引擎（Stage D §12.7）

核心纪律：
  1. 不允许把只找支持材料的确认偏误系统包装为“发现能力”；
  2. 对每条弱信号，自动检索两类反向证据：
       · 事件库中已存在的争议/撤回/更正主张（`DISPUTED` / `RETRACTED`）；
       · 本地全文库（及按需触发的有界外部搜索抓取正文）中同时提及该信号核心线索词与
         明确反例/局限/既有成熟替代方案/失败基准的独立原文，且原句必须通过 `quote_verifier.verify_quote`！
  3. 历史回放模式传入 `as_of` 时，反向证据检索同样严格执行 `published_at <= as_of`，零未来泄漏。
"""
from __future__ import annotations

from datetime import datetime, timezone
import re

from sqlalchemy import select

from ..db import raw_connect, session_scope
from ..events import source_identity as si
from ..research import quote_verifier
from ..signal_models import SignalCounterEvidence, SignalEvidenceLink, SignalSnapshot, WeakSignal
from . import scoring

_COUNTER_CUES_RE = re.compile(
    r"(?:\b(?:limitation|limitations|bottleneck|skeptic|skepticism|failed|failure|"
    r"false\s+positive|overhead|not\s+yet\s+ready|deprecated|retracted|delayed|postponed|"
    r"challenge|challenges|pushback|opposition|lawsuit|vulnerability|flaw|drawback|"
    r"already\s+established|incumbent|legacy\s+standard|non-binding)\b|"
    r"局限|瓶颈|质疑|失败|高误报|撤回|推迟|暂缓|反对|诉讼|阻力|尚未成熟|成本高昂|非强制)",
    re.I,
)
_STRONG_FALSIFY_RE = re.compile(
    r"(?:\b(?:retracted|debunked|cancelled|canceled|abandoned|struck\s+down|rejected\s+by|"
    r"falsified|disproved)\b|已撤稿|正式撤回|已被证伪|彻底放弃|裁定违宪|正式否决)",
    re.I,
)
_SENT_SPLIT_RE = re.compile(r"(?<=[.!?。！？；;\n])\s+|\n{2,}")


def _extract_counter_quote(body: str, anchor_terms: list[str]) -> tuple[dict | None, str]:
    """在正文中定位同时包含（或相邻包含）信号线索词与反向警示词的原句并做逐字核验。"""
    if not body or len(body) < 50:
        return None, "NONE"
    sents = [s.strip() for s in _SENT_SPLIT_RE.split(body) if 25 <= len(s.strip()) <= 380]
    anchors_low = [a.lower() for a in anchor_terms if a and len(a) >= 3]

    for idx, sent in enumerate(sents):
        if not (_COUNTER_CUES_RE.search(sent) or _STRONG_FALSIFY_RE.search(sent)):
            continue
        window_text = " ".join(sents[max(0, idx - 1): min(len(sents), idx + 2)]).lower()
        if anchors_low and not any(a in window_text for a in anchors_low):
            continue
        vq = quote_verifier.verify_quote(sent, None, body)
        if vq.get("quote_verified") and vq.get("snippet"):
            impact = "FALSIFIES" if _STRONG_FALSIFY_RE.search(sent) else "WEAKENS"
            return vq, impact
    return None, "NONE"


def verify_signal_counter_evidence(
    signal_id: str,
    *,
    as_of: datetime | None = None,
    launch_research_task: bool = False,
) -> dict:
    """对单条弱信号执行本地反例扫描（及可选创建有界 COUNTER_EVIDENCE 研究任务），并更新评分与生命周期。"""
    with session_scope() as s:
        sig = s.execute(select(WeakSignal).where(WeakSignal.signal_id == signal_id)).scalars().first()
        if sig is None:
            return {"ok": False, "error": "SIGNAL_NOT_FOUND"}
        concept_key = sig.concept_key
        sig_title = sig.title
        linked_aids = set(sig.linked_article_ids or [])
        linked_eids = list(sig.linked_event_ids or [])
        win_end = as_of or sig.window_end

        sup_links = list(
            s.execute(
                select(SignalEvidenceLink).where(
                    SignalEvidenceLink.signal_id == signal_id,
                    SignalEvidenceLink.role == "SUPPORTING",
                )
            ).scalars().all()
        )
        sup_identities = {lk.source_identity for lk in sup_links if lk.source_identity}

    # 提取用于反向检索的核心锚点词（兼顾中文标题、probe 正则与支撑原文专名词，严防单字泛词误伤无关文章）
    from . import detector as det_mod

    probe_obj = next((p for p in det_mod.STRUCTURAL_SIGNAL_PROBES if p["key"] == concept_key), None)
    _GENERIC_ZH_ANCHORS = {
        "跨机构", "一手", "动态", "升温", "独立源", "围绕", "浮现", "并行", "提速", "收敛", "突破",
        "服务", "贸易", "国内", "全球", "气候", "地方", "政府", "机制", "技术", "政策", "电网",
        "清洁", "调度", "运行时", "上下文", "优先级", "规制", "谈判", "分歧", "履约", "灵活性", "重构",
    }
    _GENERIC_EN_SLUG = {
        "trade", "services", "regulation", "climate", "grid", "transition", "runtime", "open",
        "table", "migration", "sensing", "soft", "coding", "agents", "data", "scientific",
        "governance", "operational", "financial", "cyber", "physics", "informed",
    }

    anchor_terms: list[str] = []
    if concept_key.startswith("concept:"):
        anchor_terms.append(concept_key.replace("concept:", "").strip())
    elif concept_key.startswith("probe:"):
        slug_words = [
            w for w in concept_key.replace("probe:", "").split("_")
            if len(w) >= 4 and w.lower() not in _GENERIC_EN_SLUG and w.lower() not in det_mod.GENERIC_CONCEPT_STOPWORDS
        ]
        anchor_terms.extend(slug_words[:3])

    con_sup = raw_connect()
    try:
        if linked_aids:
            ph_a = ",".join("?" for _ in linked_aids)
            sup_titles = con_sup.execute(
                f"SELECT original_title FROM articles WHERE article_id IN ({ph_a}) LIMIT 5",
                tuple(linked_aids),
            ).fetchall()
            from collections import Counter as _Cnt
            en_cnt: _Cnt = _Cnt()
            for (stitle,) in sup_titles:
                for w in re.findall(r"[A-Za-z][A-Za-z0-9\-]{3,}", stitle or ""):
                    wl = w.lower()
                    if (
                        wl not in det_mod.GENERIC_CONCEPT_STOPWORDS
                        and wl not in _GENERIC_EN_SLUG
                        and wl not in {
                            "with", "from", "that", "this", "into", "over", "under", "across", "before", "after",
                            "using", "based", "towards", "through", "between", "new", "more", "first", "review",
                        }
                    ):
                        en_cnt[wl] += 1
            for w, c in en_cnt.most_common(4):
                if c >= 2 or (len(anchor_terms) < 2 and len(w) >= 5):
                    if w not in anchor_terms:
                        anchor_terms.append(w)
    finally:
        con_sup.close()

    if not concept_key.startswith("probe:"):
        for tok in re.findall(r"[A-Za-z][A-Za-z0-9\-]{3,}|[\u4e00-\u9fff]{3,8}", sig_title):
            tl = tok.lower()
            if tl not in _GENERIC_ZH_ANCHORS and tl not in det_mod.GENERIC_CONCEPT_STOPWORDS and tok not in anchor_terms:
                anchor_terms.append(tok)
    anchor_terms = anchor_terms[:6]

    new_counter_items: list[dict] = []
    con = raw_connect()
    try:
        # 1) 检查关联事件中已存在的争议/撤回主张
        if linked_eids:
            ph = ",".join("?" for _ in linked_eids)
            disputed_rows = con.execute(
                f"SELECT id, event_id, claim_text, status FROM event_claims "
                f"WHERE event_id IN ({ph}) AND status IN ('DISPUTED', 'RETRACTED', 'CORRECTED')",
                tuple(linked_eids),
            ).fetchall()
            _CLAIM_STATUS_ZH = {
                "DISPUTED": "争议",
                "RETRACTED": "已撤回",
                "CORRECTED": "已更正",
            }
            for cid, eid, ctext, cstatus in disputed_rows:
                imp = "FALSIFIES" if cstatus == "RETRACTED" else "WEAKENS"
                st_zh = _CLAIM_STATUS_ZH.get(str(cstatus).upper(), "争议")
                new_counter_items.append({
                    "check_type": "DISPUTED_CLAIM",
                    "title": f"关联事件 {eid} 存在{st_zh}主张",
                    "summary": str(ctext)[:360],
                    "source": f"事件档案 {eid}",
                    "article_id": None,
                    "url": None,
                    "source_identity": f"CLAIM:{cid}",
                    "quote_snippet": str(ctext)[:300],
                    "quote_verified": True,
                    "char_start": 0,
                    "char_end": len(str(ctext)[:300]),
                    "impact": imp,
                    "published_at": None,
                })

        # 2) 在已入库全文中检索含限制/质疑/成熟竞品/风险陈述且独立于原正向同源通稿的文章
        time_clause = ""
        params: list = []
        if win_end is not None:
            win_str = win_end.isoformat(sep=" ") if isinstance(win_end, datetime) else str(win_end)
            time_clause = " AND a.published_at IS NOT NULL AND a.published_at <= ? "
            params.append(win_str)

        cand_articles: list[dict] = []
        seen_cand_aids: set[int] = set()
        for term in anchor_terms[:4]:
            if len(term) < 3:
                continue
            like_pat = f"%{term}%"
            q_rows = con.execute(
                f"""
                SELECT a.article_id, a.original_title, a.title_zh, a.original_url,
                       a.published_at, a.source_identity, p.name AS pub_name,
                       substr(COALESCE(a.clean_content, ''), 1, 3500) AS body
                FROM articles a
                LEFT JOIN publisher p ON p.pub_id = a.pub_id
                WHERE a.duplicate_of IS NULL
                  AND length(COALESCE(a.clean_content, '')) >= 120
                  {time_clause}
                  AND (a.original_title LIKE ? OR COALESCE(a.title_zh,'') LIKE ? OR a.clean_content LIKE ?)
                ORDER BY a.published_at DESC
                LIMIT 25
                """,
                tuple(params) + (like_pat, like_pat, like_pat),
            ).fetchall()
            for r in q_rows:
                aid = int(r["article_id"])
                if aid in seen_cand_aids:
                    continue
                seen_cand_aids.add(aid)
                cand_articles.append(dict(r))

        for art in cand_articles:
            aid = int(art["article_id"])
            ident = art.get("source_identity") or f"AID:{aid}"
            art_blob = f"{art.get('original_title') or ''} {art.get('title_zh') or ''} {art.get('body') or ''}"
            local_anchors = list(anchor_terms)
            if probe_obj is not None:
                m_probe = probe_obj["pattern"].search(art_blob)
                if not m_probe:
                    continue
                matched_phrase = m_probe.group(0).strip()
                if matched_phrase and matched_phrase not in local_anchors:
                    local_anchors.insert(0, matched_phrase)
            # 允许从不同独立来源（或信号支撑文章自身披露的局限章节）提取经过逐字核实的限制/反例句
            vq, impact = _extract_counter_quote(art.get("body") or "", local_anchors)
            if not vq or impact == "NONE":
                continue
            is_external_to_support = (aid not in linked_aids) and (ident not in sup_identities)
            # 若是支撑文章自身提到的工程局限，仅记为 LIMITATION (NONE/轻度提示)，不虚增外部反驳源；
            # 若是独立外部文章提出的反例/既有方案/风险，则正式计入 WEAKENS / FALSIFIES！
            eff_impact = impact if is_external_to_support else "NONE"
            ctype = (
                "NEGATIVE_RESULT"
                if eff_impact == "FALSIFIES"
                else ("MATURE_SOLUTION" if is_external_to_support else "LIMITATION")
            )
            pub_dt = None
            if art.get("published_at"):
                try:
                    pub_dt = datetime.fromisoformat(str(art["published_at"]).replace("Z", "")[:19])
                except ValueError:
                    pub_dt = None
            new_counter_items.append({
                "check_type": ctype,
                "title": art.get("title_zh") or art.get("original_title"),
                "summary": (
                    f"{'【独立反例/约束】' if is_external_to_support else '【原文披露局限】'}"
                    f"{vq['snippet'][:280]}"
                ),
                "source": art.get("pub_name") or "馆藏原文",
                "article_id": aid,
                "url": art.get("original_url"),
                "source_identity": ident,
                "quote_snippet": vq["snippet"],
                "quote_verified": True,
                "char_start": vq["char_start"],
                "char_end": vq["char_end"],
                "impact": eff_impact,
                "published_at": pub_dt,
            })
            if len(new_counter_items) >= 6:
                break
    finally:
        con.close()

    # 可选：立项一条有界 COUNTER_EVIDENCE 主动研究任务（供外部搜索深度求证）
    created_task_id: str | None = None
    if launch_research_task:
        try:
            from ..research import loop as loop_mod

            q_text = f"反向证伪核查：{sig_title} 是否已有成熟替代方案、负面基准测试、合规阻碍或失败先例？"
            t_res = loop_mod.create_task(
                task_type="COUNTER_EVIDENCE",
                mode="QUICK",
                event_id=(linked_eids[0] if linked_eids else None),
                question=q_text,
                priority=2,
            )
            created_task_id = t_res.get("task_id")
        except Exception:  # noqa: BLE001
            created_task_id = None

    # 幂等持久化反例并重算信号分数与状态
    with session_scope() as s:
        sig = s.execute(select(WeakSignal).where(WeakSignal.signal_id == signal_id)).scalars().first()
        if sig is None:
            return {"ok": False, "error": "SIGNAL_NOT_FOUND"}

        existing_ce = list(
            s.execute(select(SignalCounterEvidence).where(SignalCounterEvidence.signal_id == signal_id)).scalars().all()
        )
        existing_keys = {(c.article_id, (c.quote_snippet or "")[:80]) for c in existing_ce}

        for item in new_counter_items:
            k = (item["article_id"], (item["quote_snippet"] or "")[:80])
            if k in existing_keys:
                continue
            existing_keys.add(k)
            row = SignalCounterEvidence(
                signal_id=signal_id,
                search_task_id=created_task_id,
                check_type=item["check_type"],
                title=item["title"],
                summary=item["summary"],
                source=item["source"],
                article_id=item["article_id"],
                url=item["url"],
                source_identity=item["source_identity"],
                quote_snippet=item["quote_snippet"],
                quote_verified=bool(item["quote_verified"]),
                char_start=item["char_start"],
                char_end=item["char_end"],
                impact=item["impact"],
                published_at=item["published_at"],
                created_at=datetime.now(timezone.utc).replace(tzinfo=None),
            )
            s.add(row)
            existing_ce.append(row)

        # 按独立 source_identity 统计真正削弱/证伪该信号的外部反例数
        weak_aids = [c.article_id for c in existing_ce if c.impact == "WEAKENS" and c.article_id]
        fals_aids = [c.article_id for c in existing_ce if c.impact == "FALSIFIES" and c.article_id]
        non_art_weak = sum(1 for c in existing_ce if c.impact == "WEAKENS" and not c.article_id)
        non_art_fals = sum(1 for c in existing_ce if c.impact == "FALSIFIES" and not c.article_id)

        weak_ind = (si.count_independent_sources_for_articles(weak_aids, session=s) if weak_aids else 0) + non_art_weak
        fals_ind = (si.count_independent_sources_for_articles(fals_aids, session=s) if fals_aids else 0) + non_art_fals

        sig.counter_evidence_count = len(existing_ce)
        deb = dict(sig.debiasing_json or {})
        l1_l2_ratio = float(deb.get("l1_l2_ratio") or sig.score_primary_density or 0.6)
        new_pub_share = float(deb.get("new_publisher_share") or 0.0)

        re_scores = scoring.compute_scores(
            independent_source_count=sig.independent_source_count,
            primary_material_count=sig.primary_material_count,
            raw_mention_count=max(sig.raw_mention_count, sig.primary_material_count),
            reprint_filtered_count=sig.reprint_filtered_count,
            l1_l2_ratio=l1_l2_ratio,
            verified_quote_ratio=max(0.5, sig.score_primary_density),
            publisher_entropy=sig.publisher_entropy,
            distinct_institution_types=max(1, sig.distinct_institution_types),
            distinct_domains_count=1 + len(sig.secondary_domains or []),
            baseline_rate=sig.baseline_rate,
            recent_rate=sig.recent_rate,
            growth_ratio=sig.growth_ratio,
            new_pub_share=new_pub_share,
            span_days=3,
            has_structured_claims_or_metrics=(sig.score_actionability >= 0.55),
            counter_weakens_count=weak_ind,
            counter_falsifies_count=fals_ind,
            counter_checked=True,
        )

        sig.score_counter_resilience = re_scores["score_counter_resilience"]
        sig.confidence = re_scores["confidence"]
        sig.score_total = re_scores["score_total"]
        sig.dimensions_json = re_scores["dimensions"]

        new_state = scoring.decide_lifecycle_state(
            abstained=sig.abstained,
            independent_source_count=sig.independent_source_count,
            verified_quote_count=max(1, sig.supporting_evidence_count),
            growth_ratio=sig.growth_ratio,
            score_total=sig.score_total,
            counter_weakens_count=weak_ind,
            counter_falsifies_count=fals_ind,
            counter_checked=True,
        )
        old_state = sig.state
        if old_state != "ARCHIVED":
            sig.state = new_state

        if fals_ind > 0:
            sig.falsification_notes = (
                f"反向核查检出 {fals_ind} 个独立强反例/撤回记录（总反例记录 {len(existing_ce)} 条），"
                f"信号状态已调整为 {sig.state}。"
            )
        elif weak_ind > 0:
            sig.falsification_notes = (
                f"反向核查检出 {weak_ind} 个独立约束/竞争方案反例（总记录 {len(existing_ce)} 条），"
                "已同步下调抗压度与综合置信度，防止单向确认偏误。"
            )
        elif existing_ce:
            sig.falsification_notes = (
                f"已提取原文内披露的 {len(existing_ce)} 条边界局限说明，暂未发现外部直接证伪证据。"
            )
        else:
            sig.falsification_notes = "已完成本地全文库反例扫描，暂未发现直接反驳材料；可继续通过主动研究追踪外部反例。"

        sig.last_updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
        s.add(SignalSnapshot(
            signal_id=signal_id,
            window_end=sig.window_end,
            state=sig.state,
            score_total=sig.score_total,
            independent_source_count=sig.independent_source_count,
            counter_evidence_count=sig.counter_evidence_count,
            note=f"反向核验完成（削弱源={weak_ind}, 证伪源={fals_ind}, 原状态={old_state}→{sig.state}）",
            snapshot_at=datetime.now(timezone.utc).replace(tzinfo=None),
        ))

        return {
            "ok": True,
            "signal_id": signal_id,
            "state": sig.state,
            "score_total": sig.score_total,
            "confidence": sig.confidence,
            "counter_evidence_count": sig.counter_evidence_count,
            "weakens_independent": weak_ind,
            "falsifies_independent": fals_ind,
            "task_id": created_task_id,
            "falsification_notes": sig.falsification_notes,
        }
