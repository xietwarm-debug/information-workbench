"""
signals/scoring.py —— 弱信号 8 维度可解释评分与生命周期状态机（§12.4–§12.5）

8 个可解释维度（均归一化为 0.00..1.00，并生成中文依据说明）：
  1. primary_density        一手信源密度（L1/L2 占比 + 原文逐字核实引语比例）
  2. source_independence    独立信源分散度（二分图独立源数 + 发布机构香农熵）
  3. low_media_noise        低媒体泡沫度（剔除转载回声、营销公关与 L4/L5 聚合噪音）
  4. novelty                实体/路径新颖度（经活跃订阅源体量归一化后的基线突发增量）
  5. cross_domain_resonance 跨机构/跨领域共振（科研、监管、企业、开源等多类主体同时跟进）
  6. actionability          可验证推演性（含具体指标、法规条款、技术架构或排期节点）
  7. temporal_momentum      时间演进斜率（近期多日持续性而非单日孤立脉冲）
  8. counter_resilience     反例抗压度（经反向证伪检索后是否存活，发现强反例立即扣减）
"""
from __future__ import annotations

import math


SIGNAL_STATES = (
    "CLUE",
    "PENDING_VERIFICATION",
    "OBSERVING",
    "STRENGTHENING",
    "TREND_CANDIDATE",
    "WEAKENING",
    "FALSIFIED",
    "ARCHIVED",
    "INSUFFICIENT_DATA",
)


def _clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, float(v)))


def compute_scores(
    *,
    independent_source_count: int,
    primary_material_count: int,
    raw_mention_count: int,
    reprint_filtered_count: int,
    l1_l2_ratio: float,
    verified_quote_ratio: float,
    publisher_entropy: float,
    distinct_institution_types: int,
    distinct_domains_count: int,
    baseline_rate: float,
    recent_rate: float,
    growth_ratio: float,
    new_pub_share: float,
    span_days: int,
    has_structured_claims_or_metrics: bool,
    counter_weakens_count: int = 0,
    counter_falsifies_count: int = 0,
    counter_checked: bool = False,
) -> dict:
    # 1) 一手信源密度
    s_primary = _clamp(0.60 * l1_l2_ratio + 0.40 * verified_quote_ratio)
    exp_primary = (
        f"L1/L2 权威或一手材料占比 {round(l1_l2_ratio * 100)}%，"
        f"原文逐字核实引语占比 {round(verified_quote_ratio * 100)}%"
    )

    # 2) 独立信源分散度（结合二分图独立源数与机构香农熵）
    ind_base = _clamp((independent_source_count - 1) / 4.0)
    ent_norm = _clamp(publisher_entropy / math.log(max(2, independent_source_count + 1)))
    s_indep = _clamp(0.65 * ind_base + 0.35 * ent_norm)
    if new_pub_share > 0.75:
        s_indep = _clamp(s_indep * 0.72)
    exp_indep = (
        f"经 source_identity 二分图去重后共 {independent_source_count} 个独立机构信源"
        f"（机构熵 {publisher_entropy:.2f}"
        + (f"，新接入源占比偏高已折减" if new_pub_share > 0.75 else "")
        + "）"
    )

    # 3) 低媒体泡沫度（转载率越低、L1/L2 越高得分越高）
    reprint_ratio = reprint_filtered_count / max(1, raw_mention_count)
    s_low_noise = _clamp(1.0 - 0.75 * reprint_ratio - 0.25 * max(0.0, 1.0 - l1_l2_ratio))
    exp_noise = (
        f"原始提及 {raw_mention_count} 篇，已折叠同源转载 {reprint_filtered_count} 篇"
        f"（有效独立材料 {primary_material_count} 份）"
    )

    # 4) 实体/路径新颖度（归一化频率相对历史基线的涌现倍数，含小样本平滑）
    if baseline_rate <= 1e-6:
        raw_nov = 0.78 if independent_source_count >= 2 else 0.45
        base_desc = "历史基线窗口接近零提及（新出现议题）"
    else:
        raw_nov = _clamp(math.log1p(max(0.0, growth_ratio - 1.0)) / math.log(6.0) + 0.25)
        base_desc = f"归一化频率为历史基线的 {growth_ratio:.1f} 倍"
    if new_pub_share > 0.75:
        raw_nov = _clamp(raw_nov * 0.70)
    s_novelty = _clamp(raw_nov)
    exp_novelty = base_desc + ("（已做活跃信源体量归一化）" if baseline_rate > 0 else "（已做小样本保守折算）")

    # 5) 跨机构/跨领域共振
    inst_score = _clamp((distinct_institution_types - 1) / 2.5)
    dom_score = _clamp((distinct_domains_count - 1) / 2.0)
    s_cross = _clamp(0.70 * inst_score + 0.30 * dom_score + 0.15)
    exp_cross = f"覆盖 {distinct_institution_types} 类不同属性机构、{max(1, distinct_domains_count)} 个学科/行业领域"

    # 6) 可验证推演性
    s_action = _clamp(
        (0.55 if has_structured_claims_or_metrics else 0.30)
        + 0.25 * verified_quote_ratio
        + (0.15 if independent_source_count >= 3 else 0.05)
    )
    exp_action = (
        "包含可核查量化指标、法规条款或明确工程节点"
        if has_structured_claims_or_metrics
        else "已有初步方向陈述，待补充量化指标或正式细则"
    )

    # 7) 时间演进斜率与持续性
    span_factor = _clamp((max(1, span_days) - 1) / 5.0)
    growth_factor = _clamp((growth_ratio - 0.8) / 3.0)
    s_momentum = _clamp(0.50 * span_factor + 0.50 * growth_factor + 0.10)
    exp_momentum = f"窗口内跨 {max(1, span_days)} 天持续出现，变化斜率系数 {growth_ratio:.2f}"

    # 8) 反例抗压度
    if counter_falsifies_count >= 2:
        s_resilience = 0.08
        exp_resilience = f"检出 {counter_falsifies_count} 条强证伪反例，核心前提已被推翻"
    elif counter_falsifies_count == 1:
        s_resilience = 0.22
        exp_resilience = "检出 1 条强反向证据，信号置信度显著下调"
    elif counter_weakens_count > 0:
        s_resilience = _clamp(0.68 - 0.14 * counter_weakens_count, 0.25, 0.70)
        exp_resilience = f"反向核查发现 {counter_weakens_count} 条局限/竞争性反例，需审慎跟踪"
    elif counter_checked:
        s_resilience = 0.82
        exp_resilience = "已完成本地与反例检索，暂未发现直接证伪材料"
    else:
        s_resilience = 0.55
        exp_resilience = "尚未完成深度外部反向证伪检索，保持中性保守分"

    weights = {
        "primary_density": 0.17,
        "source_independence": 0.20,
        "low_media_noise": 0.10,
        "novelty": 0.15,
        "cross_domain_resonance": 0.10,
        "actionability": 0.10,
        "temporal_momentum": 0.08,
        "counter_resilience": 0.10,
    }
    raw_map = {
        "primary_density": s_primary,
        "source_independence": s_indep,
        "low_media_noise": s_low_noise,
        "novelty": s_novelty,
        "cross_domain_resonance": s_cross,
        "actionability": s_action,
        "temporal_momentum": s_momentum,
        "counter_resilience": s_resilience,
    }
    weighted = sum(raw_map[k] * w for k, w in weights.items())
    if counter_falsifies_count >= 2:
        weighted *= 0.38
    elif counter_falsifies_count == 1:
        weighted *= 0.62

    score_total = round(_clamp(weighted) * 100.0, 1)

    # 小样本与反例约束下的真实置信度（绝不虚标 0.99）
    sample_cap = _clamp(0.32 + 0.13 * min(independent_source_count, 4) + 0.12 * verified_quote_ratio, 0.20, 0.88)
    if counter_falsifies_count > 0:
        sample_cap = min(sample_cap, 0.28)
    elif counter_weakens_count > 0:
        sample_cap = max(0.25, sample_cap - 0.08 * counter_weakens_count)
    confidence = round(_clamp(0.55 * weighted + 0.45 * sample_cap, 0.15, 0.88), 2)

    dimensions = [
        {"key": "primary_density", "label": "一手信源密度", "score": round(s_primary, 3), "explanation": exp_primary},
        {"key": "source_independence", "label": "独立信源分散度", "score": round(s_indep, 3), "explanation": exp_indep},
        {"key": "low_media_noise", "label": "低媒体泡沫度", "score": round(s_low_noise, 3), "explanation": exp_noise},
        {"key": "novelty", "label": "实体/路径新颖度", "score": round(s_novelty, 3), "explanation": exp_novelty},
        {"key": "cross_domain_resonance", "label": "跨领域共振度", "score": round(s_cross, 3), "explanation": exp_cross},
        {"key": "actionability", "label": "可验证推演性", "score": round(s_action, 3), "explanation": exp_action},
        {"key": "temporal_momentum", "label": "时间演进斜率", "score": round(s_momentum, 3), "explanation": exp_momentum},
        {"key": "counter_resilience", "label": "反例抗压度", "score": round(s_resilience, 3), "explanation": exp_resilience},
    ]

    return {
        "score_primary_density": round(s_primary, 3),
        "score_independence": round(s_indep, 3),
        "score_low_noise": round(s_low_noise, 3),
        "score_novelty": round(s_novelty, 3),
        "score_cross_domain": round(s_cross, 3),
        "score_actionability": round(s_action, 3),
        "score_momentum": round(s_momentum, 3),
        "score_counter_resilience": round(s_resilience, 3),
        "confidence": confidence,
        "score_total": score_total,
        "dimensions": dimensions,
    }


def decide_lifecycle_state(
    *,
    abstained: bool,
    independent_source_count: int,
    verified_quote_count: int,
    growth_ratio: float,
    score_total: float,
    counter_weakens_count: int = 0,
    counter_falsifies_count: int = 0,
    counter_checked: bool = False,
) -> str:
    if abstained:
        return "INSUFFICIENT_DATA"
    if counter_falsifies_count >= 2 or (counter_falsifies_count >= 1 and independent_source_count <= 2):
        return "FALSIFIED"
    if counter_falsifies_count == 1 or (
        counter_weakens_count >= 2 and counter_weakens_count >= independent_source_count
    ):
        return "WEAKENING"
    if independent_source_count < 2:
        return "CLUE"
    if verified_quote_count == 0:
        return "PENDING_VERIFICATION"
    if independent_source_count >= 4 and score_total >= 68.0 and counter_checked and counter_falsifies_count == 0:
        return "TREND_CANDIDATE"
    if independent_source_count >= 3 and growth_ratio >= 1.5 and score_total >= 58.0:
        return "STRENGTHENING"
    if independent_source_count >= 2 and score_total >= 46.0:
        return "OBSERVING"
    return "PENDING_VERIFICATION"
