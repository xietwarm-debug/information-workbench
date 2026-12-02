"""
signals/opportunity.py —— 基于已核实正反证据的定性机会假设推演（Stage D §12.6）

红线铁律（Zero Fabricated Quantitative Forecasts）：
  · 严格禁止编造市场规模（TAM/SAM/SOM）、投资回报率（ROI/IRR）、复合年化增长率（CAGR）、
    预期营收金额或成功概率百分比！
  · 所有输出字段（痛点、目标用户、触发变化、现有方案局限、证据缺口、风险、证伪条件、后续求证问题）
    均为定性可检验研究框架，且经过确定性正则卫兵 `sanitize_qualitative_list()` 二次过滤。
"""
from __future__ import annotations

from ..material_migration import archive_document

from datetime import datetime, timezone
import hashlib
import re

from sqlalchemy import select

from ..analysis.client import AiBudgetExceeded, AiCallError, AiNotConfigured, chat_json
from ..db import session_scope
from ..signal_models import (
    OpportunityHypothesisRow,
    SignalCounterEvidence,
    SignalEvidenceLink,
    WeakSignal,
)

SYSTEM_OPPORTUNITY_HYPOTHESIS = """你是严谨的产业与技术研究分析师。请基于给定的早期弱信号、已核实原文引语及反向证伪记录，构建一份**纯定性、可证伪**的《机会假设卡片》（JSON）。
严格铁律：
1. 严禁编造任何市场规模（TAM/SAM/SOM）、复合增长率（CAGR）、投资回报率（ROI）、营收预测金额或成功概率百分比！
2. 必须明确区分“已有原文证据支撑的变化”与“尚待验证的假设缺口”，并给出清晰可执行的证伪条件（什么事实出现即证明此机会不成立）。
3. 返回纯 JSON 对象，包含键：
   title (字符串), target_industry (字符串), why_now_trigger (字符串),
   pain_points (字符串数组, 2~4条), target_users (字符串数组, 2~4条),
   existing_solutions (字符串数组, 2~4条，说明现有方案局限),
   evidence_gaps (字符串数组, 2~4条), risks (字符串数组, 2~4条),
   falsification_conditions (字符串数组, 2~4条), followup_questions (字符串数组, 2~4条)。"""

# ---------------------------------------------------------------------------
# v0.6.2 SIG-03：结构化声明 + 证据绑定（整句拒绝，而非"删术语留数值"）
#   一次"预测声明" = 指标术语 + 可量化数值 (+ 预测语气 / 该指标本身即预测性)；
#   若整句没有可核验出处（来源/年报/公报/according to/audit…），整句拒绝；
#   有出处的历史事实与原始统计数字必须原样保留。
# ---------------------------------------------------------------------------
_SENT_KEEP_RE = re.compile(r".+?(?:[。．！？?；;\n]|\.(?=\s|$)|$)")

# 1) 指标术语（财务 / 市场规模 / 成功率 / 回报率）
_METRIC_RE = re.compile(
    r"(?:\b(?:TAM|SAM|SOM|CAGR|ROI|IRR|ARR|NPV|EBITDA|payback\s+period|success\s+probability|"
    r"success\s+rate|probability\s+of\s+success|likelihood\s+of\s+success|win\s+rate|annual\s+revenue|"
    r"revenue|turnover|sales|profit\s+margin|gross\s+margin|net\s+income|market\s+(?:size|share|"
    r"opportunity|value)|addressable\s+market|return\s+on\s+investment|compound\s+annual\s+growth\s+rate|"
    r"growth\s+rate|valuation|user\s+growth)\b|"
    r"成功率|成功概率|概率|营收|营业收入|收入|营业额|销售额|毛利|净利|利润|市场规模|市场空间|市场价值|"
    r"可服务市场|总可及市场|回报率|投资回报|内部收益率|年复合增长|复合增长率|增长率|估值|市值|现金流|回本周期)",
    re.I,
)
# 2) 可量化数值（金额 / 百分比 / 倍数 / 亿万元级规模）
_QUANTITY_RE = re.compile(
    r"(?:\$\s*\d|[¥￥]\s*\d|\d+(?:\.\d+)?\s*(?:%|％|倍|\bx\b)|"
    r"\d+(?:\.\d+)?\s*(?:万亿|千亿|百亿|亿|千万|百万|万|千)\s*(?:美元|美金|人民币|元|港元)?|"
    r"\d+(?:\.\d+)?\s*(?:billion|million|trillion|bn|mn)\b|\d+(?:\.\d+)?\s*(?:美元|人民币|元))",
    re.I,
)
# 3) 预测/承诺语气（未来时、保证、预计）
_PREDICTIVE_RE = re.compile(
    r"(?:\b(?:will\s+(?:reach|hit|grow|be|exceed|achieve|generate|deliver)|is\s+expected\s+to|"
    r"expected\s+to\s+reach|projected\s+to|is\s+projected|forecast(?:ed)?\s+to|is\s+forecast|"
    r"is\s+estimated\s+to|estimated\s+at|guaranteed|guarantee|could\s+reach|should\s+reach|"
    r"grow\s+at|grow\s+by|by\s+20\d\d)\b|"
    r"预计|预期|预测|将达|将达到|将突破|有望|可达|可达到|保证|确保达到|或将|或达|增速为|年增长)",
    re.I,
)
# 4) 本身即预测性的指标：出现与该指标相邻的数值即为预测声明
_INHERENT_FORECAST_METRIC_RE = re.compile(
    r"(?:\b(?:TAM|SAM|SOM|CAGR|ROI|IRR|ARR|NPV|payback\s+period|success\s+probability|success\s+rate|"
    r"probability\s+of\s+success|likelihood\s+of\s+success|win\s+rate|return\s+on\s+investment|"
    r"compound\s+annual\s+growth\s+rate|market\s+(?:size|opportunity|value))\b|"
    r"成功率|成功概率|市场规模|市场空间|市场价值|可服务市场|总可及市场|回报率|投资回报|内部收益率|"
    r"年复合增长|复合增长率)",
    re.I,
)
# 5) 证据绑定：可核验出处（保留有出处的历史事实与原始统计数字）
_EVIDENCE_BINDING_RE = re.compile(
    r"(?:\b(?:according\s+to|as\s+reported\s+by|reported\s+by|per\s+the|sourced\s+from|cited\s+in|"
    r"source\s*[:：]|sources?\s*[:：])|"
    r"\b(?:annual\s+report|quarterly\s+report|earnings\s+report|press\s+release|financial\s+statements?|"
    r"audited|official\s+statistics|statistical\s+bulletin|dataset|filing|10-K|20-F)\b|"
    r"来源|出处|数据来源|引自|转引自|年报|年度报告|财报|季报|半年报|公报|统计公报|官方统计|招股书|"
    r"公告|审计报告|披露)",
    re.I,
)
# 6) 出处被明确否认（"无需出处/来源不明/未注明来源"）时，绑定视为无效
_NO_SOURCE_RE = re.compile(
    r"(?:无需出处|无出处|没有出处|未注明(?:来源|出处)|无来源|来源不明|来源[:：]?\s*(?:无|不明|未知|缺失|不详)|"
    r"出处[:：]?\s*(?:无|不明|未知|缺失|不详)|未经核实|不提供出处|"
    r"without\s+(?:a\s+)?source|no\s+source|source\s+unknown|unverified|uncited|without\s+citation)",
    re.I,
)
# 兼容旧引用名：历史脚本（scripts/v05_live_acceptance.py、scripts/v05_signal_eval.py）用它扫描
# 已生成卡片里是否残留预测类术语。合并"预测性指标 + 预测语气"，语义比旧的"术语/规模"正则更严、不放宽。
_FORBIDDEN_FORECAST_RE = re.compile(
    "|".join(p.pattern for p in (_INHERENT_FORECAST_METRIC_RE, _PREDICTIVE_RE)),
    re.I,
)


def _split_sentences(text: str) -> list[str]:
    return [s for s in _SENT_KEEP_RE.findall(str(text or "")) if s.strip()]


def _metric_adjacent_quantity(sentence: str) -> bool:
    """预测性指标术语的相邻窗口（≤28 字符）内出现可量化数值。"""
    for m in _INHERENT_FORECAST_METRIC_RE.finditer(sentence):
        if _QUANTITY_RE.search(sentence[m.end(): m.end() + 28]):
            return True
        if _QUANTITY_RE.search(sentence[max(0, m.start() - 20): m.start()]):
            return True
    return False


def is_unbound_forecast_claim(sentence: str) -> bool:
    """判断单句是否构成"未绑定可核验出处的财务/规模/概率预测声明"（SIG-03 核心判定）。"""
    s = str(sentence or "")
    if not s.strip():
        return False
    has_quantity = bool(_QUANTITY_RE.search(s))
    if has_quantity and _metric_adjacent_quantity(s):
        return True
    if has_quantity and _METRIC_RE.search(s) and _PREDICTIVE_RE.search(s):
        return True
    # 纯预测语气 + 金额/比例，即使未命中具体指标术语（如 "guaranteed 50% returns"）
    if has_quantity and _PREDICTIVE_RE.search(s):
        return True
    return False


def _bound_historical_fact(sentence: str, evidence_ids: list[int]) -> bool:
    """Only an exact, current, verified source quote can retain a historical number.

    IDs are looked up locally; text prefixes and caller-supplied URLs confer no trust.
    Forecasts remain disallowed even when a source makes them.
    """
    if _PREDICTIVE_RE.search(sentence) or not re.search(r"\b(?:19|20)\d{2}\b", sentence):
        return False
    from ..models import Article
    from ..research_models import EvidenceDiscovery
    from ..evidence_version import digest
    from ..events.source_identity import independence_of_article, _load_registry
    with session_scope() as session:
        lookup = _load_registry(session)
        for eid in evidence_ids:
            if not isinstance(eid, int):
                continue
            evidence = session.get(EvidenceDiscovery, eid)
            if not evidence or not evidence.quote_verified or evidence.verification_status != "CURRENT":
                continue
            article = session.get(Article, evidence.article_id)
            if not article or not article.original_url or evidence.content_digest != digest(article.clean_content or ""):
                continue
            identity = independence_of_article(article, lookup=lookup)
            if identity.uncertain or not identity.independent:
                continue
            quote = (evidence.raw_quote or "").strip()
            if sentence.strip() == quote and (article.clean_content or "").count(quote) == 1:
                return True
    return False


def sanitize_qualitative_text(text: str | None, *, evidence_ids: list[int] | None = None) -> str:
    """整句拒绝未绑定出处的财务/规模/成功率预测（不做术语替换，不留残值）。"""
    if not text:
        return ""
    raw = str(text).strip()
    kept: list[str] = []
    for sent in _split_sentences(raw):
        numeric_claim = bool(_METRIC_RE.search(sent) and _QUANTITY_RE.search(sent))
        if (is_unbound_forecast_claim(sent) or numeric_claim) and not (
                evidence_ids and _bound_historical_fact(sent, evidence_ids)):
            continue
        kept.append(sent)
    return "".join(kept).strip()


def sanitize_qualitative_list(items: list | None, fallback: list[str]) -> list[str]:
    if not isinstance(items, list):
        return fallback
    out: list[str] = []
    for raw in items:
        s = sanitize_qualitative_text(str(raw or ""))
        if len(s) >= 4:
            out.append(s[:260])
    return out[:5] if out else fallback


def _clean_or_fallback(value: str | None, fallback_text: str, limit: int | None = None) -> str:
    """整句拒绝后若字段被清空，回退到规则化定性文案，绝不保留残值。"""
    s = sanitize_qualitative_text(value or "")
    if len(s) < 2:
        s = sanitize_qualitative_text(fallback_text or "")
    if len(s) < 2:
        s = "【原文含未绑定出处的财务/规模/成功率预测，已整句阻断；该字段需补充可核验出处后再填】"
    return s[:limit] if limit else s


def _rule_grounded_hypothesis(sig: WeakSignal, quotes: list[str], counters: list[str]) -> dict:
    dom = sig.domain or "跨领域"
    lead_q = quotes[0][:140] if quotes else (sig.what_changed or sig.title)
    counter_hint = counters[0][:140] if counters else "现有成熟替代方案的迁移惯性与实际工程集成复杂度"

    return {
        "title": f"定性研究假设：{sig.title[:60]}带来的工具/合规或架构切入机会",
        "target_industry": f"{dom}及相关上下游基础设施/专业服务方",
        "why_now_trigger": sanitize_qualitative_text(
            f"{sig.what_changed or ''} 核心原文依据：「{lead_q}」"
        ),
        "pain_points": [
            f"在「{sig.title[:36]}」出现新变化后，组织缺乏标准化评估、合规核验或自动化适配工具",
            "多源政策/技术规范快速演进导致人工跟踪与存量系统改造成本上升",
        ],
        "target_users": [
            f"{dom}领域的研发架构团队、技术决策者与安全/合规负责人",
            "受标准、接口或监管细则变动直接影响的跨境及企业级服务团队",
        ],
        "existing_solutions": [
            "依赖人工研读公报、静态规则库或封闭专有方案，难以响应跨机构新规范与实时上下文变化",
            f"反向证据提示既有约束：{sanitize_qualitative_text(counter_hint)}",
        ],
        "evidence_gaps": [
            "缺少真实生产环境大规模落地的成本对比与长期稳定性实测数据",
            "需核实下游客户是否将其列为刚性采购/合规必选项而非短期试验",
            "需补充关键标准组织或监管机构的最终强制执行时间表原文",
        ],
        "risks": [
            "头部平台或基础设施厂商直接将能力内置为免费默认特性，挤压独立工具空间",
            "政策征求意见稿或早期社区提案在落地阶段大幅缩水或延期",
            f"确认偏误风险：{sig.uncertainty_note or '样本仍处于早期窗口'}",
        ],
        "falsification_conditions": [
            "若未来 2~3 个月无新增独立机构跟进采用，且相关标准/提案停滞或撤回，则该假设证伪",
            "若实测表明现有成熟开源或商业方案无需架构改造即可低成本覆盖该痛点，则独立机会不成立",
            "若反向检索证实核心性能/合规收益仅在特定极端基准下成立、无法泛化，则降级归档",
        ],
        "followup_questions": [
            f"针对「{sig.title[:32]}」，目前是否有独立第三方的生产环境复现或反面评测报告？",
            "主要受影响企业或监管对象在公开意见函中提出了哪些具体的工程实施障碍？",
            "现有头部开源项目或行业龙头是否已公布直接竞争的路线图？",
        ],
    }


def build_opportunity_hypothesis(
    signal_id: str,
    *,
    use_ai: bool = True,
    model: str | None = None,
) -> dict:
    from ..config import settings
    if not getattr(settings, "opportunity_enabled", False):
        return {"ok": False, "error": "OPPORTUNITY_DISABLED", "reason": "Opportunity generation requires independently validated evidence binding."}
    with session_scope() as s:
        sig = s.execute(select(WeakSignal).where(WeakSignal.signal_id == signal_id)).scalars().first()
        if sig is None:
            return {"ok": False, "error": "SIGNAL_NOT_FOUND"}

        if sig.review_status == "NEEDS_REVIEW":
            return {"ok": False, "error": "SIGNAL_REVIEW_REQUIRED"}

        ev_links = list(
            s.execute(
                select(SignalEvidenceLink).where(
                    SignalEvidenceLink.signal_id == signal_id,
                    SignalEvidenceLink.quote_verified.is_(True),
                )
            ).scalars().all()
        )
        ce_rows = list(
            s.execute(
                select(SignalCounterEvidence).where(SignalCounterEvidence.signal_id == signal_id)
            ).scalars().all()
        )

        quotes = [lk.quote_snippet for lk in ev_links if lk.quote_snippet]
        counters = [c.summary for c in ce_rows if c.summary]
        fallback = _rule_grounded_hypothesis(sig, quotes, counters)

        ai_data: dict | None = None
        credits = 0.0
        gen_mode = "RULE_GROUNDED"

        if use_ai:
            user_prompt = (
                f"弱信号标题：{sig.title}\n"
                f"所属领域：{sig.domain}\n"
                f"发生了什么变化：{sig.what_changed}\n"
                f"为何属于早期信号：{sig.why_early}\n"
                f"不确定性说明：{sig.uncertainty_note}\n"
                f"已核实原文引语（共 {len(quotes)} 条）：\n"
                + "\n".join(f"- [{i+1}] {q[:240]}" for i, q in enumerate(quotes[:4]))
                + "\n反向证伪/局限记录：\n"
                + ("\n".join(f"- {c[:220]}" for c in counters[:3]) if counters else "- 暂无直接反驳，需重点推演潜在失效条件")
            )
            try:
                res = chat_json(
                    "signal_opportunity",
                    SYSTEM_OPPORTUNITY_HYPOTHESIS,
                    user_prompt,
                    model=model,
                    max_tokens=1100,
                    stage=3,
                )
                if isinstance(res.get("data"), dict):
                    ai_data = res["data"]
                    credits = float(res.get("credits") or 0.0)
                    gen_mode = "AI_GROUNDED"
            except (AiNotConfigured, AiBudgetExceeded, AiCallError, Exception):  # noqa: BLE001
                ai_data = None

        src = ai_data or fallback
        # v0.6.2 SIG-03：所有字段（含 AI 输出）逐句过"结构化预测声明 + 证据绑定"守卫，命中即整句拒绝
        title = _clean_or_fallback(src.get("title"), fallback["title"], 290)
        target_ind = _clean_or_fallback(src.get("target_industry"), fallback["target_industry"], 155)
        why_now = _clean_or_fallback(src.get("why_now_trigger"), fallback["why_now_trigger"], 800)
        pain_points = sanitize_qualitative_list(src.get("pain_points"), fallback["pain_points"])
        target_users = sanitize_qualitative_list(src.get("target_users"), fallback["target_users"])
        existing_sols = sanitize_qualitative_list(src.get("existing_solutions"), fallback["existing_solutions"])
        ev_gaps = sanitize_qualitative_list(src.get("evidence_gaps"), fallback["evidence_gaps"])
        risks = sanitize_qualitative_list(src.get("risks"), fallback["risks"])
        fals_conds = sanitize_qualitative_list(src.get("falsification_conditions"), fallback["falsification_conditions"])
        followups = sanitize_qualitative_list(src.get("followup_questions"), fallback["followup_questions"])

        hid = "OH" + hashlib.sha1(signal_id.encode("utf-8")).hexdigest()[:16]
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        hyp_status = "FALSIFIED" if sig.state == "FALSIFIED" else ("WEAKENED" if sig.state == "WEAKENING" else "HYPOTHESIS")

        row = s.execute(
            select(OpportunityHypothesisRow).where(OpportunityHypothesisRow.signal_id == signal_id)
        ).scalars().first()
        if row is None:
            row = OpportunityHypothesisRow(
                hypothesis_id=hid,
                signal_id=signal_id,
                title=title,
                target_industry=target_ind,
                why_now_trigger=why_now,
                pain_points=pain_points,
                target_users=target_users,
                existing_solutions=existing_sols,
                evidence_gaps=ev_gaps,
                risks=risks,
                falsification_conditions=fals_conds,
                followup_questions=followups,
                status=hyp_status,
                generation_mode=gen_mode,
                credits=credits,
                created_at=now,
                updated_at=now,
            )
            s.add(row)
        else:
            archive_document(s, row)
            row.title = title
            row.target_industry = target_ind
            row.why_now_trigger = why_now
            row.pain_points = pain_points
            row.target_users = target_users
            row.existing_solutions = existing_sols
            row.evidence_gaps = ev_gaps
            row.risks = risks
            row.falsification_conditions = fals_conds
            row.followup_questions = followups
            row.status = hyp_status
            row.generation_mode = gen_mode
            row.credits = round(float(row.credits or 0.0) + credits, 4)
            row.updated_at = now

        row.taxonomy_version = "v0.6.4"
        row.review_status = "AUTO"
        row.review_note = None
        s.flush()
        return {
            "ok": True,
            "hypothesis_id": row.hypothesis_id,
            "signal_id": signal_id,
            "title": row.title,
            "target_industry": row.target_industry,
            "why_now_trigger": row.why_now_trigger,
            "pain_points": row.pain_points,
            "target_users": row.target_users,
            "existing_solutions": row.existing_solutions,
            "evidence_gaps": row.evidence_gaps,
            "risks": row.risks,
            "falsification_conditions": row.falsification_conditions,
            "followup_questions": row.followup_questions,
            "status": row.status,
            "generation_mode": row.generation_mode,
            "credits": row.credits,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }
