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
from ..material_evidence import reviewed_direct_claim
from ..models import Article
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
    r"falsified|disproved|withdrawn|scrapped|deprecated\s+entirely)\b|"
    r"已撤稿|正式撤回|撤回|撤销|废止|叫停|放弃|已被证伪|彻底放弃|裁定违宪|正式否决|驳回|推翻)",
    re.I,
)
_SENT_SPLIT_RE = re.compile(r"(?<=[.!?。！？；;\n])\s+|\n{2,}")

# ---------------------------------------------------------------------------
# v0.6.2 SIG-02：主张范围 / 否定范围 / 引用范围 判定（分层降级，绝不靠单词命中直接 FALSIFIES）
# ---------------------------------------------------------------------------
# 子句切分：分号/逗号/冒号/句末标点，以及转折连词（否定范围不会跨子句边界）
_CLAUSE_SPLIT_RE = re.compile(
    r"(?<=[;:，；：、])\s*|\s+\b(?:but|however|yet|although|though|while|whereas|despite|whereas|instead)\b\s+|"
    r"(?<=[。！？!?])\s*",
    re.I,
)
# 否定词（英/中）：只在其所在子句内对强证伪线索词生效
_NEGATOR_RE = re.compile(
    r"(?:\b(?:not|never|no\s+longer|neither|nor|none|nothing|nobody|without|denied|denies|deny|"
    r"refuted\s+claims?|ruled\s+out|refused|failed\s+to|fail\s+to|lacks?|untrue|false|unfounded|unsubstantiated)\b|"
    r"n['’]t\b|未|没有|没|并未|并非|不是|不再|从未|否认|驳斥|无从|不存在|绝非|未获)",
    re.I,
)
# 引述他人观点 / 传闻（reported speech）：不构成本方独立结论
_REPORTED_SPEECH_RE = re.compile(
    r"(?:\b(?:according\s+to|allegedly|reportedly|claimed|claims|claiming|argued|argues|suggested|suggests|"
    r"asserted|alleged|rumou?red?|rumou?rs?|critics?|skeptics?|detractors?|some\s+say|sources\s+say|"
    r"said|says|stated|states|wrote|writes|noted\s+that|believes?\s+that|is\s+said\s+to|purportedly|so-called)\b|"
    r"据.{0,8}(?:称|报道|说|透露)|有人(?:称|认为|说)|外媒(?:称|报道)|传闻|据说|消息(?:称|人士)|"
    r"质疑(?:称|者|认为)|所谓|(?:声称|宣称|表示|指出|爆料)|(?:认为|指出)(?:该|其)?(?:方案|标准|项目|计划))",
    re.I,
)
# 反事实 / 条件 / 假设 / 将来时（不是已发生事实）
_HYPOTHETICAL_RE = re.compile(
    r"(?:\b(?:if|unless|suppose|supposing|assuming|had\s+\w+\s+(?:been|not)|would\s+have|would\s+be|"
    r"could\s+have|might\s+have|were\s+to|otherwise|in\s+the\s+event|potential(?:ly)?|risk\s+that|"
    r"fear(?:s|ed)?\s+that|expected\s+to\s+be|planned\s+to\s+be|scheduled\s+to|will\s+be|"
    r"threatened\s+to\s+be|poised\s+to\s+be|may\s+(?:have\s+been|be)|might\s+be|could\s+be|"
    r"appears?\s+to|seems?\s+to|supposedly|unconfirmed)\b|"
    r"如果|若|假如|倘若|一旦|否则|可能|或将|恐将|恐|预计将被|拟被|将要|将会|潜在|理论上)",
    re.I,
)
# 本方独立实验结果（真实强证伪的正例特征：自家实验/独立重复实验报告相反结论）
_FIRST_PARTY_EXPERIMENT_RE = re.compile(
    r"(?:\b(?:our|we|ours)\b[^.]{0,80}?\b(?:independent\s+)?(?:experiment|experiments|replicat\w+|study|"
    r"benchmark(?:s)?|measurement|measurements|tests?|audit|trial)\b|"
    r"\b(?:independent|third-party|peer-reviewed)\s+(?:experiment|replication|study|audit|test)s?\b|"
    r"我方|我们的?(?:独立)?(?:实验|复现|重复实验|实测|评测|审计)|独立(?:实验|复现|评测|测算))",
    re.I,
)
_QUOTE_CHARS = ('"', "'", "“", "”", "‘", "’", "「", "」", "『", "』", "《", "》", "`")


def _clause_bounds(text: str) -> list[tuple[int, int]]:
    bounds: list[tuple[int, int]] = []
    start = 0
    for m in _CLAUSE_SPLIT_RE.finditer(text):
        end = m.start()
        if end > start:
            bounds.append((start, end))
        start = max(start, m.end())
    if start < len(text):
        bounds.append((start, len(text)))
    return bounds or [(0, len(text))]


def _clause_of(text: str, pos: int) -> str:
    for a, b in _clause_bounds(text):
        if a <= pos <= b:
            return text[a:b]
    return text


def _inside_quotes(text: str, pos: int) -> bool:
    """判断 pos 是否落在引号区间内（引述他人观点的直接特征）。"""
    depth = 0
    for i, ch in enumerate(text):
        if ch in _QUOTE_CHARS:
            depth = 1 - depth
        if i == pos:
            return depth == 1
    return False


def classify_claim_scope(sentence: str) -> dict:
    """判定一句含强证伪线索词的话是否真的构成本方强证伪主张（v0.6.2 SIG-02）。

    返回 {impact, reason, flags}：
      · impact 为 None 表示该句不构成强证伪（保留原 WEAKENS/NONE 语义，由上层决定）；
      · 出现否定范围/双重否定/引述他人/反事实或条件句时，返回**降级**判定
        （UNVERIFIED / PENDING_REVIEW），绝不直接给出 FALSIFIES；
      · 只有"未受范围影响 + 有本方独立实验/独立重复证据"或"未受范围影响的直接事实陈述"
        才保留 FALSIFIES（真实强证伪正例不可丢）。
    """
    text = str(sentence or "")
    strong = _STRONG_FALSIFY_RE.search(text)
    if not strong:
        return {"impact": None, "reason": "NO_STRONG_CLAIM_CUE", "flags": []}

    cue_pos = strong.start()
    clause = _clause_of(text, cue_pos)
    flags: list[str] = []

    negators = _NEGATOR_RE.findall(clause)
    if len(negators) >= 2:
        flags.append("DOUBLE_NEGATION")
    elif len(negators) == 1:
        flags.append("NEGATION_SCOPE")
    if _inside_quotes(text, cue_pos):
        flags.append("QUOTED_ATTRIBUTION")
    if _REPORTED_SPEECH_RE.search(clause) or _REPORTED_SPEECH_RE.search(text):
        flags.append("REPORTED_SPEECH")
    if _HYPOTHETICAL_RE.search(clause) or (
        _HYPOTHETICAL_RE.search(text) and not _FIRST_PARTY_EXPERIMENT_RE.search(text)
    ):
        flags.append("CONDITIONAL_OR_COUNTERFACTUAL")
    if _FIRST_PARTY_EXPERIMENT_RE.search(text):
        flags.append("FIRST_PARTY_EXPERIMENT")

    if "NEGATION_SCOPE" in flags:
        return {"impact": "UNVERIFIED", "reason": "NEGATION_SCOPE_否定句被误读为证伪", "flags": flags}
    if "DOUBLE_NEGATION" in flags:
        return {"impact": "PENDING_REVIEW", "reason": "DOUBLE_NEGATION_双重否定需人工复核", "flags": flags}
    if "QUOTED_ATTRIBUTION" in flags or "REPORTED_SPEECH" in flags:
        return {"impact": "PENDING_REVIEW", "reason": "REPORTED_SPEECH_引述他人观点", "flags": flags}
    if "CONDITIONAL_OR_COUNTERFACTUAL" in flags:
        return {"impact": "UNVERIFIED", "reason": "CONDITIONAL_OR_COUNTERFACTUAL_条件/反事实句", "flags": flags}
    return {"impact": "FALSIFIES", "reason": "DIRECT_STRONG_CLAIM", "flags": flags}


def _extract_counter_quote(body: str, anchor_terms: list[str]) -> tuple[dict | None, str]:
    """在正文中定位同时包含（或相邻包含）信号线索词与反向警示词的原句并做逐字核验。

    v0.6.2 SIG-02：强证伪线索词命中后必须先过 `classify_claim_scope` 的主张范围分析；
    否定句 / 引述他人观点 / 双重否定 / 反事实条件句一律降级为 UNVERIFIED 或 PENDING_REVIEW，
    只有未受范围影响的直接结论（含本方独立实验）才保留 FALSIFIES。
    """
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
        scope = classify_claim_scope(sent)
        if scope["impact"] is None:
            impact = "WEAKENS"
        else:
            impact = scope["impact"]
        vq = quote_verifier.verify_quote(sent, None, body)
        if vq.get("quote_verified") and vq.get("snippet"):
            vq["claim_impact"] = impact
            vq["claim_reason"] = scope["reason"]
            vq["claim_flags"] = scope["flags"]
            return vq, impact
    return None, "NONE"


def reviewed_counter_impact(article, signal_id, quote, proposed):
    """Bind the reviewed claim and its impact to this signal and verbatim passage."""
    meta = getattr(article, "source_metadata", None)
    for item in (meta.get("reviewed_direct_claims") or []) if isinstance(meta, dict) else []:
        if (isinstance(item, dict) and item.get("signal_id") == signal_id
                and item.get("impact") == proposed and item.get("quote") == quote
                and reviewed_direct_claim(article, item.get("claim"), quote)):
            return proposed
    return "PENDING_REVIEW"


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
    downgraded_n = 0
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
                imp = "PENDING_REVIEW"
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
                    "quote_verified": False,
                    "char_start": None,
                    "char_end": None,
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
            # v0.6.2 SIG-02：范围降级（否定/引述/反事实）保留记录但**不计入** weakens/falsifies 计数。
            downgraded = False
            if not is_external_to_support:
                eff_impact = "NONE"
            elif impact in ("FALSIFIES", "WEAKENS"):
                # A matched sentence is a candidate until its bearing on this signal is reviewed.
                with session_scope() as review_session:
                    eff_impact = reviewed_counter_impact(review_session.get(Article, aid), signal_id, vq["snippet"], impact)
                downgraded = eff_impact == "PENDING_REVIEW"
            elif impact in ("UNVERIFIED", "PENDING_REVIEW"):
                eff_impact = impact
                downgraded = True
            else:
                eff_impact = "NONE"
            if eff_impact == "FALSIFIES":
                ctype = "NEGATIVE_RESULT"
            elif downgraded:
                ctype = "SCOPE_DOWNGRADED"
                downgraded_n += 1
            elif is_external_to_support:
                ctype = "MATURE_SOLUTION"
            else:
                ctype = "LIMITATION"
            pub_dt = None
            if art.get("published_at"):
                try:
                    pub_dt = datetime.fromisoformat(str(art["published_at"]).replace("Z", "")[:19])
                except ValueError:
                    pub_dt = None
            prefix = "【独立反例/约束】"
            if downgraded:
                prefix = f"【主张范围降级·不计入证伪：{vq.get('claim_reason') or eff_impact}】"
            elif not is_external_to_support:
                prefix = "【原文披露局限】"
            new_counter_items.append({
                "check_type": ctype,
                "title": art.get("title_zh") or art.get("original_title"),
                "summary": f"{prefix}{vq['snippet'][:280]}",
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
        existing_keys = {(c.article_id, c.source_identity, c.quote_snippet): c for c in existing_ce}

        for item in new_counter_items:
            k = (item["article_id"], item["source_identity"], item["quote_snippet"])
            if k in existing_keys:
                existing_keys[k].impact = item["impact"]
                continue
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
            existing_keys[k] = row

        # 按独立 source_identity 统计真正削弱/证伪该信号的外部反例数
        weak_aids = [c.article_id for c in existing_ce if c.impact == "WEAKENS" and c.article_id]
        fals_aids = [c.article_id for c in existing_ce if c.impact == "FALSIFIES" and c.article_id]

        weak_ind = (si.count_independent_sources_for_articles(weak_aids, session=s) if weak_aids else 0)
        fals_ind = (si.count_independent_sources_for_articles(fals_aids, session=s) if fals_aids else 0)

        sig.counter_evidence_count = sum(c.impact in ("WEAKENS", "FALSIFIES") and bool(c.quote_verified) for c in existing_ce)
        deb = dict(sig.debiasing_json or {})
        primary_ratio = sig.primary_material_count / max(1, sig.deduped_material_count or 0)
        verified_quotes = sum(bool(link.quote_verified) for link in sup_links)
        new_pub_share = float(deb.get("new_publisher_share") or 0.0)

        re_scores = scoring.compute_scores(
            independent_source_count=sig.independent_source_count,
            primary_material_count=sig.primary_material_count,
            raw_mention_count=max(sig.raw_mention_count, sig.primary_material_count),
            reprint_filtered_count=sig.reprint_filtered_count,
            primary_ratio=primary_ratio,
            verified_quote_ratio=verified_quotes / max(1, len(sup_links)),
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
            verified_quote_count=verified_quotes,
            growth_ratio=sig.growth_ratio,
            score_total=sig.score_total,
            counter_weakens_count=weak_ind,
            counter_falsifies_count=fals_ind,
            counter_checked=True,
        )
        old_state = sig.state
        if old_state != "ARCHIVED" and sig.review_status != "NEEDS_REVIEW":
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

        downgraded_total = sum(
            1 for c in existing_ce if str(c.impact or "").upper() in ("UNVERIFIED", "PENDING_REVIEW")
        )
        if downgraded_total:
            sig.falsification_notes = (
                f"{sig.falsification_notes} 另有 {downgraded_total} 条命中强证伪词但属否定句/引述他人观点/"
                "双重否定/条件反事实句，已按主张范围判定降级为 UNVERIFIED / PENDING_REVIEW，不计入证伪计数。"
            )

        sig.last_updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
        s.add(SignalSnapshot(
            taxonomy_version=sig.taxonomy_version, review_status=sig.review_status, review_note=sig.review_note,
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
            "scope_downgraded": downgraded_total,
            "task_id": created_task_id,
            "falsification_notes": sig.falsification_notes,
        }
