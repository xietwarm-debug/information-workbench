"""
signals/opportunity.py —— 基于已核实正反证据的定性机会假设推演（Stage D §12.6）

红线铁律（Zero Fabricated Quantitative Forecasts）：
  · 严格禁止编造市场规模（TAM/SAM/SOM）、投资回报率（ROI/IRR）、复合年化增长率（CAGR）、
    预期营收金额或成功概率百分比！
  · 所有输出字段（痛点、目标用户、触发变化、现有方案局限、证据缺口、风险、证伪条件、后续求证问题）
    均为定性可检验研究框架，且经过确定性正则卫兵 `sanitize_qualitative_list()` 二次过滤。
"""
from __future__ import annotations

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

# 严禁出现在机会假设中的伪造商业预测模式
_FORBIDDEN_FORECAST_RE = re.compile(
    r"(?:\b(?:TAM|SAM|SOM|CAGR|ROI|IRR|ARR)\b|"
    r"(?:市场规模|潜在市场|年均复合增长|复合增长率|投资回报率|预计营收|预期收入|商业化空间将达|成功率可达)"
    r"[^。；\n]{0,30}\d+|"
    r"\$\s*\d+(?:\.\d+)?\s*(?:billion|trillion|million|bn|mn)\s*(?:market|opportunity|tam)|"
    r"\d+(?:\.\d+)?\s*(?:万亿|千亿|百亿)(?:元|美元)?(?:市场|规模|空间))",
    re.I,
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


def sanitize_qualitative_text(text: str | None) -> str:
    """剥离任何试图混入 TAM/ROI/虚构市场规模数字的语句。"""
    if not text:
        return ""
    cleaned = str(text).strip()
    if _FORBIDDEN_FORECAST_RE.search(cleaned):
        cleaned = _FORBIDDEN_FORECAST_RE.sub("【定性需求待实证，不作无根据规模估算】", cleaned)
    return cleaned


def sanitize_qualitative_list(items: list | None, fallback: list[str]) -> list[str]:
    if not isinstance(items, list):
        return fallback
    out: list[str] = []
    for raw in items:
        s = sanitize_qualitative_text(str(raw or ""))
        if len(s) >= 4:
            out.append(s[:260])
    return out[:5] if out else fallback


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
    with session_scope() as s:
        sig = s.execute(select(WeakSignal).where(WeakSignal.signal_id == signal_id)).scalars().first()
        if sig is None:
            return {"ok": False, "error": "SIGNAL_NOT_FOUND"}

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
        title = sanitize_qualitative_text(src.get("title") or fallback["title"])[:290]
        target_ind = sanitize_qualitative_text(src.get("target_industry") or fallback["target_industry"])[:155]
        why_now = sanitize_qualitative_text(src.get("why_now_trigger") or fallback["why_now_trigger"])[:800]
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
