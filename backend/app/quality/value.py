"""
value.py —— 信息价值体系（v0.2.1 核心）

设计要点（任务书 §05）：
1. **内容类型** 与 **知识领域** 是两个独立维度（12 种内容类型 × 12 个领域）；
2. **价值层级** S/A/B/C/D/U 由多维评分 + 硬门槛决定，不是一个总分拍脑袋；
3. 所有判断都是**可解释规则**（每条给出 reasons），AI 只在第 3 层做深度分析并覆盖/补充；
4. 科研论文、数据集**不天然低价值也不天然高价值**：默认封顶 B，除非出现"首次/突破/临床试验"类信号；
5. 未分析的内容一律 `U`，绝不因为"最新"被当成重要信息。

数据来源：标题 + 正文 + 机构类型 + 来源等级 + 时间状态 + 同事件关联数。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

# ---------------------------------------------------------------- 枚举
CONTENT_KINDS = {
    "MAJOR_EVENT": "重大事件与变化",
    "POLICY": "政策及监管变化",
    "ECON_DATA": "经济统计与重要数据",
    "SCIENCE": "科学突破与重要研究",
    "TECH_RELEASE": "新技术及产品发布",
    "BUSINESS": "企业及产业动态",
    "PAPER": "专业研究论文",
    "DATASET": "科研数据集",
    "ROUTINE": "例行公告",
    "EVENT_PROMO": "活动预告",
    "MARKETING": "营销与公关内容",
    "OTHER": "其他内容",
}

VALUE_TIERS = {
    "S": "重大变化：可能改变较大范围的社会/经济/技术/产业/政策环境",
    "A": "重要信息：值得主动阅读，有明确新信息、影响或研究价值",
    "B": "专业价值：对特定行业或研究主题有价值，不必进全局首页",
    "C": "常规更新：例行报告、常规数据、一般论文、活动信息",
    "D": "低价值与噪声：重复、营销、低信息密度",
    "U": "尚未判断：未经充分分析或缺少必要证据",
}


# 弱信号词：出现在正文/标题里只能算半个证据（避免单靠 "approve/ban" 就判成政策）
SIG_WEAK: dict[str, list[str]] = {
    "policy": ["approve", "approved", "adopted", "ratified", "take effect", "takes effect",
               "signed into law", "ban", "mandate", "生效", "批准", "禁止", "禁令",
               "requirement", "obligation", "guidance"],
    "routine": ["advisory", "security advisory", "vulnerability", "cve-", "patch tuesday",
                "monthly", "quarterly", "weekly", "roundup", "newsletter", "digest",
                "press release", "bulletin", "月度", "季度", "公报"],
}

TIMELESS_KINDS = {"PAPER", "DATASET", "ROUTINE"}

DOMAINS_ALL = {"信息技术与人工智能", "商业、产业与企业动态", "工程、制造与基础设施",
               "人文、历史与文化", "数学与基础科学", "生命科学与医疗健康",
               "能源、资源与生态环境", "经济、金融与资本市场", "政治、政策与法律",
               "国际关系与地缘政治", "教育与社会发展", "人口与社会趋势"}

# ---------------------------------------------------------------- 规则信号
SIG = {
    # 只保留"结构性变化"的词：普通 announce/adopted 不再算重大事件
    # （独立评测显示 v0.2.1 早期把 19 条判成 MAJOR_EVENT，而参考只有 1 条）
    "major": ["停火", "ceasefire", "紧急状态", "state of emergency", "弹劾", "impeach",
              "辞职", "resign", "政变", "coup", "宣战", "declaration of war",
              "禁运", "embargo", "断交", "severe sanction package", "违约", "default",
              "破产", "bankruptcy filing", "熔断", "circuit breaker", "停产", "shutdown"],
    "policy": ["政策", "法规", "条例", "征求意见", "实施办法", "管理办法", "指引", "监管规定",
               "新规", "监管新规", "policy", "regulation", "regulatory", "directive",
               "consultation paper", "sanctions", "export control", "法案", "条例草案",
               "行政令", "executive order", "tariff", "关税", "反垄断", "antitrust",
               "phase out", "phase-out"],
    "econ": ["同比", "环比", "GDP", "CPI", "PPI", "PMI", "失业率", "就业", "通胀", "inflation",
             "interest rate", "key interest rates", "basis points", "bps", "利率", "加息", "降息",
             "monetary policy decision", "rate decision", "holds rates", "raises rates", "cuts rates",
             "statistics", "统计", "indicator", "指数", "index", "survey results", "household survey",
             "data release", "statistical release", "statistical notice", "statistics release",
             "数据发布", "统计公报",
             "labour force survey", "national accounts", "balance of payments", "国际收支",
             "unemployment", "payroll", "retail sales", "industrial production", "贸易额",
             "trade deficit", "surplus", "季度", "quarterly", "年度", "annual data"],
    "science": ["首次", "突破", "首次发现", "首次证实", "临床试验", "iii 期", "phase 3",
                "phase iii", "疗效", "efficacy", "randomized trial", "breakthrough",
                "first-in-class", "关键试验", "观测到", "detected", "重子", "引力波",
                "cryo-em 结构", "结构解析", "researchers discover", "study finds",
                "scientists find", "reveals", "mechanism"],
    "tech": ["发布", "推出", "开源", "上线", "generally available", "open-source release",
             "launches", "launch", "released", "release", "unveils", "unveiled", "introduces",
             "ships", "rolls out", "debuts", "now available", "announces general availability",
             "新模型", "新芯片", "芯片发布", "sdk release", "版本更新", "engine release",
             "update", "upgrade", "adds support", "expands availability"],
    "business": ["财报", "营收", "净利润", "融资", "IPO", "上市首日", "裁员", "扩产",
                 "订单", "季度业绩", "revenue", "earnings", "funding round",
                 "valuation", "layoffs", "capacity expansion", "backlog", "acquisition",
                 "appoints", "partnership", "joint venture", "agreement with", "invests",
                 "expands", "opens new", "plant", "factory", "合作", "签约", "投产"],
    "routine": ["例行", "月度", "每周", "周报", "月报", "年报", "定期", "例行发布会",
                "monthly", "weekly", "annual report", "routine", "scheduled",
                "统计公报", "数据发布", "新闻发布",
                # 例行发布物：讲话/纪要/记录/通告/公告/清单——避免被当成"政策变化"
                "speech", "remarks", "minutes", "record", "readout", "notice",
                "bulletin", "newsletter", "roundup", "digest", "agenda", "calendar",
                "advisory", "catalogue", "catalog", "listing", "update to the",
                "讲话", "会议纪要", "例会", "通告", "公告", "简报", "清单"],
    "promo": [" webinar", "路演", "报名", "注册", "优惠", "折扣", "限时", "促销",
              "register now", "join us", "sign up", "discount", "limited offer",
              "sponsored", "广告", "推广"],
    "paper": ["arxiv", "doi", "预印本", "preprint", "biorxiv", "medrxiv", "abstract",
              "peer-reviewed", "论文", "期刊", "journal", "et al."],
    "dataset": ["dataset", "数据集", "数据下载", "occurrence download", "zenodo",
                "dryad", "figshare", "repository", "数据仓库", "metadata record"],
}

SOURCE_CAPS = {  # 某些采集通道天然更可能是论文/数据集
    "api:arxiv": "PAPER", "api:biorxiv": "PAPER", "api:datacite": "DATASET",
    "api:zenodo": "DATASET", "api:hal": "PAPER", "api:clinicaltrials": "SCIENCE",
}


@dataclass
class ValueAssessment:
    content_kind: str = "OTHER"
    value_tier: str = "U"
    impact_scope: float = 0.0
    novelty: float = 0.0
    evidence_value: float = 0.0
    long_term_impact: float = 0.0
    uniqueness: float = 0.0
    completeness: float = 0.0
    global_importance: float = 0.0
    domain_importance: float = 0.0
    confidence: float = 0.0
    reasons: list[str] = field(default_factory=list)
    method: str = "rule"          # rule / ai / rule+ai
    content_domain: str | None = None
    content_domains: list[str] = field(default_factory=list)
    domain_method: str = "unknown"
    domain_confidence: float = 0.0
    topic_tags: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "content_kind": self.content_kind,
            "value_tier": self.value_tier,
            "impact_scope": round(self.impact_scope, 1),
            "novelty": round(self.novelty, 1),
            "evidence_value": round(self.evidence_value, 1),
            "long_term_impact": round(self.long_term_impact, 1),
            "uniqueness": round(self.uniqueness, 1),
            "completeness": round(self.completeness, 1),
            "global_importance": round(self.global_importance, 1),
            "domain_importance": round(self.domain_importance, 1),
            "confidence": round(self.confidence, 2),
            "reasons": self.reasons,
            "method": self.method,
            "content_domain": self.content_domain,
            "content_domains": self.content_domains,
            "domain_method": self.domain_method,
            "domain_confidence": self.domain_confidence,
            "topic_tags": self.topic_tags,
        }


def _hits(text: str, words: list[str]) -> list[str]:
    t = text.lower()
    out = []
    for w in words:
        if w.lower() in t:
            out.append(w)
    return out


def detect_content_kind(title: str, body: str, *, source_tier: str | None = None,
                        collector: str | None = None,
                        publisher_type: str | None = None,
                        channel_content_type: str | None = None,
                        url_hint: str | None = None) -> tuple[str, list[str]]:
    """内容类型判定：加权打分（标题命中权重 3，正文命中权重 1），取最高分且达到阈值者。

    为什么不用"命中即返回"：v0.2.0/v0.2.1 早期版本这样做，导致大量文章因为正文里
    偶然出现一个词就被判成 POLICY（644/1449）。改成打分后 OTHER 才是真正的"看不出类型"。
    """
    title = title or ""
    text = title + "\n" + (body or "")[:5000]
    reasons: list[str] = []
    authority = publisher_type in ("政府部门", "金融监管机构", "中央银行", "国际组织",
                                   "统计机构", "标准组织")

    # 活动/预告：标题明确是活动就用 EVENT_PROMO（独立评测里有 12 条这类曾被判成 OTHER）
    if re.search(r"(webinar|register now|sign up for|研讨会|说明会|报名|峰会|大会|论坛|conference "
                 r"\d{4}|summit|workshop|call for (papers|participation)|征稿)", title or "", re.I):
        return "EVENT_PROMO", ["标题为活动/预告"]

    # 采集通道强信号（API 适配器本身说明了类型）
    if collector in ("api:arxiv", "api:biorxiv", "api:hal"):
        return "PAPER", ["采集通道 %s → 论文" % collector]
    if collector in ("api:datacite", "api:zenodo"):
        return "DATASET", ["采集通道 %s → 数据集" % collector]
    if collector == "api:clinicaltrials":
        return "SCIENCE", ["临床试验注册库 → 科研成果"]

    # URL 强信号
    if re.search(r"(arxiv\.org/abs|doi\.org/10\.1101|biorxiv|medrxiv|researchsquare|ssrn\.com)",
                 url_hint or "", re.I):
        return "PAPER", ["URL 指向预印本/论文"]

    scores: dict[str, float] = {}
    hit_log: dict[str, list[str]] = {}
    for kind, sig in (("POLICY", "policy"), ("ECON_DATA", "econ"), ("SCIENCE", "science"),
                      ("TECH_RELEASE", "tech"), ("BUSINESS", "business"), ("DATASET", "dataset"),
                      ("PAPER", "paper"), ("ROUTINE", "routine"),
                      ("MARKETING", "promo"), ("MAJOR_EVENT", "major")):
        th = _hits(title, SIG[sig])
        bh = _hits(text, SIG[sig])
        title_w = 5.0 if sig == "routine" else 3.0   # 标题里的"讲话/纪要/通告/清单"是发布物形态，最可靠
        sc = title_w * len(th) + 1.0 * len(set(bh) - set(th))
        # 弱信号只有半个权重：单靠 "approved / monthly / advisory" 不足以定类型
        if sig in SIG_WEAK:
            wth = [h for h in _hits(title, SIG_WEAK[sig]) if h not in th]
            wbh = [h for h in _hits(text, SIG_WEAK[sig]) if h not in bh]
            sc += 1.5 * len(wth) + 0.5 * len(set(wbh))
        scores[kind] = sc
        hit_log[kind] = (th + [h for h in bh if h not in th])[:4]

    # 权威机构对政策/统计类加权（但不足以凭一个词就判定）
    # 权威机构只在"标题已有对应信号"时加权，避免凭机构身份造出 POLICY
    if authority:
        if _hits(title, SIG["policy"]):
            scores["POLICY"] += 1.0
        if _hits(title, SIG["econ"]):
            scores["ECON_DATA"] += 1.0
    # 营销/活动：标题命中即为强信号
    if _hits(title, SIG["promo"]):
        scores["MARKETING"] += 4.0
    # 数据集需要多点支撑
    if scores["DATASET"] < 4:
        scores["DATASET"] = 0.0

    # 纯"新闻稿"标题：没有其它强证据时归为例行公告（避免被 release/announce 吸走）
    if re.match(r"^\s*(press release|news release|media release|新闻稿|新闻发布|媒体报道)", title or "", re.I):
        alt = max((k for k in ("POLICY", "ECON_DATA", "SCIENCE", "TECH_RELEASE", "BUSINESS",
                               "MAJOR_EVENT")), key=lambda k: scores[k])
        if scores[alt] < 6:      # 只有真正强证据才改变类型
            return "ROUTINE", ["标题为新闻稿且无强类型证据"]

    best = max(scores, key=scores.get)
    best_score = scores[best]
    # 并列或极接近时优先 ROUTINE：讲话/纪要/通告/清单属于例行发布物，不是政策变化
    if best in ("POLICY", "TECH_RELEASE", "BUSINESS") and \
            scores.get("ROUTINE", 0.0) >= best_score - 1.0 and \
            (title or "") and _hits(title, SIG["routine"]):
        best, best_score = "ROUTINE", scores["ROUTINE"]
    # 阈值：至少 3 分（=1 个标题命中 或 3 个正文不同词）
    if best_score < 3:
        if (channel_content_type or "") == "数据统计":
            return "ECON_DATA", ["渠道内容类型=数据统计（弱证据）"]
        if (channel_content_type or "") == "研究成果":
            return "PAPER", ["渠道内容类型=研究成果（弱证据）"]
        return "OTHER", ["未命中足够强的类型信号"]
    reasons.append("%s 得分 %.1f（%s）" % (best, best_score, "、".join(hit_log[best])))
    if best == "MARKETING" and re.search(r"(webinar|register|报名|研讨会|conference|大会|峰会)",
                                         text, re.I):
        return "EVENT_PROMO", reasons
    if best == "MAJOR_EVENT":
        # 重大事件只有当它同时具备政策/技术/商业属性时才单独成类，否则并入最接近的类别
        alt = max((k for k in ("POLICY", "TECH_RELEASE", "BUSINESS", "SCIENCE")),
                  key=lambda k: scores[k])
        if scores[alt] >= 3:
            reasons.append("并入 %s（重大事件信号与其重叠）" % alt)
            return alt, reasons
        return "MAJOR_EVENT", reasons
    return best, reasons


def assess(*, title: str, body: str, published_at: datetime | None,
           time_state: str, source_tier: str | None, publisher_type: str | None,
           publisher_score: float | None, content_kind: str | None = None,
           collector: str | None = None, channel_content_type: str | None = None,
           relation_group_size: int = 1, extraction_status: str = "ok",
           url_hint: str | None = None, publisher_domain: str | None = None,
           channel_domain: str | None = None,
           now: datetime | None = None) -> ValueAssessment:
    """多维评估 + 层级判定（规则实现，可解释）"""
    now = now or datetime.now(timezone.utc)
    a = ValueAssessment()
    kind, kres = detect_content_kind(title, body, source_tier=source_tier, collector=collector,
                                     publisher_type=publisher_type,
                                     channel_content_type=channel_content_type,
                                     url_hint=url_hint)
    a.content_kind = content_kind or kind
    a.reasons.extend(kres)
    text = (title or "") + "\n" + (body or "")[:6000]
    length = len((body or "").strip())
    numbers = len(re.findall(r"\d+(?:\.\d+)?%?|\d{4}年|\d+亿|\d+万", text))

    # ---- impact_scope
    impact = 30.0
    if a.content_kind in ("MAJOR_EVENT", "POLICY"):
        impact += 35
    elif a.content_kind == "ECON_DATA":
        impact += 25
    elif a.content_kind in ("SCIENCE", "TECH_RELEASE"):
        impact += 18
    elif a.content_kind == "BUSINESS":
        impact += 12
    elif a.content_kind in ("PAPER", "DATASET"):
        impact += 2
    elif a.content_kind in ("ROUTINE", "EVENT_PROMO", "MARKETING"):
        impact -= 10
    if publisher_type in ("国际组织", "中央银行", "政府部门", "金融监管机构", "统计机构",
                          "证券交易所", "标准组织"):
        impact += 12
        a.reasons.append("机构类型权威：%s" % publisher_type)
    if source_tier == "L1":
        impact += 6
    elif source_tier in ("L3", "L4", "L5"):
        impact -= 15
    if _hits(text, ["全球", "全国", "所有", "global", "nationwide", "全行业", "across the"]):
        impact += 6
        a.reasons.append("影响范围为全局性表述")
    a.impact_scope = max(0, min(100, impact))

    # ---- novelty
    nov = 40.0
    if a.content_kind in ("MAJOR_EVENT", "SCIENCE", "TECH_RELEASE", "POLICY"):
        nov += 18
    if _hits(title, ["首次", "首个", "first", "new", "新规", "新", "首次发布"]):
        nov += 10
        a.reasons.append("标题含首次/新")
    if a.content_kind in ("ROUTINE", "PAPER", "DATASET"):
        nov -= 12
    if time_state == "BACKFILL":
        nov -= 20
        a.reasons.append("历史补采，新颖性下调")
    if relation_group_size >= 4:
        nov -= 16
        a.reasons.append("同一事件已有 %d 条相关报道" % relation_group_size)
    a.novelty = max(0, min(100, nov))

    # ---- evidence_value
    ev = 35.0
    if source_tier == "L1":
        ev += 30
        a.reasons.append("一手来源（L1）")
    elif source_tier == "L2":
        ev += 12
    elif source_tier in ("L3", "L4", "L5"):
        ev -= 15
    if numbers >= 3:
        ev += 12
        a.reasons.append("含 %d 处可核数字" % numbers)
    if _hits(text, ["原文", "全文", "附件", "报告全文", "pdf", "statistics", "dataset"]):
        ev += 8
    if extraction_status == "ok":
        ev += 8
    elif extraction_status == "failed":
        ev -= 12
        a.reasons.append("正文缺失，证据价值下调")
    a.evidence_value = max(0, min(100, ev))

    # ---- long_term_impact
    lt = 30.0
    if a.content_kind in ("POLICY", "MAJOR_EVENT"):
        lt += 32
    elif a.content_kind in ("SCIENCE", "TECH_RELEASE"):
        lt += 22
    elif a.content_kind == "ECON_DATA":
        lt += 12
    elif a.content_kind in ("ROUTINE", "EVENT_PROMO", "MARKETING"):
        lt -= 15
    if _hits(text, ["生效", "五年", "长期", "战略", "2030", "2035", "roadmap",
                    "长期影响", "制度"]):
        lt += 10
    a.long_term_impact = max(0, min(100, lt))

    # ---- uniqueness（重复/聚合降低）
    uniq = 70.0 - min(40, (relation_group_size - 1) * 10)
    if a.content_kind in ("DATASET", "ROUTINE"):
        uniq -= 20
    if length and length < 300:
        uniq -= 10
    a.uniqueness = max(0, min(100, uniq))

    # ---- completeness
    comp = 20.0
    comp += min(45, length / 60.0)
    if numbers >= 2:
        comp += 12
    if extraction_status == "ok":
        comp += 15
    elif extraction_status == "partial":
        comp += 5
    a.completeness = max(0, min(100, comp))
    if comp < 40:
        a.reasons.append("信息完整性不足（正文 %d 字）" % length)

    # ---- 汇总（全球 vs 专业，两个口径分开）
    a.global_importance = (0.32 * a.impact_scope + 0.22 * a.novelty + 0.16 * a.evidence_value +
                           0.20 * a.long_term_impact + 0.10 * a.uniqueness)
    a.domain_importance = (0.30 * a.evidence_value + 0.25 * a.novelty +
                           0.25 * a.completeness + 0.20 * a.long_term_impact)

    # ---- confidence：信号越多越可信
    conf = 0.35
    conf += 0.15 if source_tier == "L1" else 0.05 if source_tier == "L2" else 0
    conf += 0.15 if numbers >= 3 else 0.05 if numbers >= 1 else 0
    conf += 0.15 if extraction_status == "ok" else 0
    conf += 0.10 if published_at is not None else -0.15
    conf += 0.10 if len(kres) > 0 else 0
    a.confidence = max(0.0, min(1.0, conf))

    # ---- 层级（硬门槛）
    a.value_tier = _decide_tier(a, time_state=time_state, extraction_status=extraction_status,
                               published_at=published_at)
    a.reasons.append("全球重要性 %.0f / 专业重要性 %.0f / 置信度 %.2f"
                     % (a.global_importance, a.domain_importance, a.confidence))
    dom, secondary, dmethod, dconf, dtags = infer_domain(
        title, body, publisher_domain=publisher_domain, channel_domain=channel_domain,
        source_tier=source_tier)
    a.content_domain = dom
    a.content_domains = secondary
    a.domain_method = dmethod
    a.domain_confidence = dconf
    a.topic_tags = dtags
    if dmethod == "inherited":
        a.reasons.append("领域未能从内容判定，暂继承机构领域（低置信）")
    return a


def _decide_tier(a: ValueAssessment, *, time_state: str, extraction_status: str,
                 published_at: datetime | None) -> str:
    # 未判断
    if extraction_status == "failed" and a.completeness < 25:
        return "U"
    if published_at is None or time_state in ("UNKNOWN_DATE",):
        # 时间未知 → 不进首页，但可以有专业价值
        return "B" if a.domain_importance >= 60 else "U"
    if time_state == "FUTURE_DATE":
        return "B" if a.domain_importance >= 65 else "U"
    if a.confidence < 0.35:
        return "U"

    # 噪声
    if a.content_kind in ("MARKETING", "EVENT_PROMO") and a.impact_scope < 55:
        return "D"
    if a.content_kind == "ROUTINE" and a.global_importance < 45:
        return "C"

    # 论文/数据集：默认封顶 B（不天然低价值，也不占据首页）
    if a.content_kind in TIMELESS_KINDS:
        if a.global_importance >= 72 and a.novelty >= 65 and _has_breakthrough_hint(a):
            return "A"
        return "B" if a.domain_importance >= 50 else "C"

    # S/A 必须同时满足：全球重要性 + 影响范围 + 完整性 + 置信度（缺一不可）
    if (a.global_importance >= 76 and a.impact_scope >= 70 and a.completeness >= 45
            and a.confidence >= 0.55):
        return "S"
    if (a.global_importance >= 62 and a.impact_scope >= 55 and a.completeness >= 32
            and a.confidence >= 0.45):
        return "A"
    if a.domain_importance >= 58 or a.global_importance >= 50:
        return "B"
    if a.global_importance >= 34:
        return "C"
    return "D"


def _has_breakthrough_hint(a: ValueAssessment) -> bool:
    return any("科研信号" in r or "首次" in r for r in a.reasons)



# ---------------------------------------------------------------- 领域推断（内容驱动）
# 三级权重：STRONG=4（强特征词，几乎只出现在该领域）、MEDIUM=2、WEAK=1（通用词）
# 之前的实现把 "dataset/doi/arxiv/preprint" 这类**格式词**当成"数学与基础科学"，
# 导致大量论文/数据集被错误归入数学（独立评测里数学领域 系统 19 条 vs 参考 4 条）。
DOMAIN_STRONG: dict[str, list[str]] = {
    "信息技术与人工智能": ["人工智能", "大模型", "llm", "semiconductor", "半导体", "gpu", "芯片",
                    "kubernetes", "kubernetes", "cybersecurity", "网络安全", "open-source model",
                    "机器学习", "machine learning", "neural network", "transformer", "agentic"],
    "生命科学与医疗健康": ["临床试验", "clinical trial", "randomized", "vaccine", "疫苗", "patient",
                    "患者", "cancer", "癌", "genome", "基因", "protein", "蛋白", "fda approval",
                    "covid", "influenza", "antibiotic", "抗体", "diagnosis", "诊断",
                    "cell", "细胞", "molecular", "分子", "bacteria", "细菌", "virus", "病毒",
                    "immune", "免疫", "enzyme", "酶", "metabolic", "代谢", "genomic", "基因组"],
    "经济、金融与资本市场": ["央行", "central bank", "interest rate", "利率", "inflation", "通胀",
                    "gdp", "cpi", "monetary policy", "债券收益率", "credit spread", "汇率",
                    "fiscal deficit", "财政赤字", "bank capital", "金融稳定"],
    "政治、政策与法律": ["regulation", "监管规定", "法案", "legislation", "court ruling", "判决",
                   "sanction", "制裁", "antitrust", "反垄断", "parliament",
                   "议会", "executive order", "政策文件", "征求意见", "新规"],
    "国际关系与地缘政治": ["geopolit", "地缘", "ceasefire", "停火", "nato", "diplomatic",
                    "外交", "bilateral", "multilateral", "un security council", "安理会",
                    "territorial", "军事演习", "military exercise", "arms control"],
    "能源、资源与生态环境": ["电网", "grid operator", "renewable", "可再生", "solar", "光伏",
                    "wind farm", "风电场", "emission", "排放", "carbon", "碳", "oil price",
                    "原油", "natural gas", "天然气", "nuclear plant", "核电", "biodiversity"],
    "工程、制造与基础设施": ["manufactur", "制造", "factory", "工厂", "infrastructure", "基础设施",
                    "railway", "铁路", "bridge", "桥梁", "aircraft", "aerospace", "iso standard",
                    "国家标准", "supply chain equipment", "工业自动化", "semiconductor equipment"],
    "数学与基础科学": ["quantum", "量子", "particle physics", "粒子", "astronom", "天文", "galaxy",
                  "cryo-em", "theorem", "定理", "topology", "数论", "chemistry", "化学合成",
                  "gravitational wave", "引力波", "crystallograph"],
    "教育与社会发展": ["curriculum", "课程", "pisa", "timss", "student achievement", "学生成绩",
                  "teacher training", "教师培训", "university enrollment", "入学率", "school funding"],
    "人口与社会趋势": ["census", "普查", "population growth", "人口增长", "migration", "移民",
                  "fertility rate", "生育率", "ageing", "老龄化", "labour force", "劳动力参与",
                  "household survey", "家庭调查"],
    "商业、产业与企业动态": ["earnings", "财报", "revenue", "营收", "merger", "并购", "acquisition",
                    "ipo", "market share", "市场份额", "layoffs", "裁员",
                    "joint venture", "合资", "capacity expansion", "扩产"],
    "人文、历史与文化": ["archive", "档案", "museum", "博物馆", "library collection", "馆藏",
                   "archaeolog", "考古", "historiograph", "史学", "manuscript", "手稿",
                   "cultural heritage", "文化遗产", "humanities"],
}
DOMAIN_MEDIUM: dict[str, list[str]] = {
    "信息技术与人工智能": ["software", "软件", "cloud", "云计算", "developer", "开发者", "database",
                    "algorithm", "算法", "robot", "机器人", "internet", "互联网", "platform"],
    "生命科学与医疗健康": ["health", "医疗", "疾病", "disease", "hospital", "医院", "therapy",
                    "治疗", "biological", "生物", "medrxiv", "biorxiv", "医学"],
    "经济、金融与资本市场": ["bank", "银行", "market", "市场", "bond", "债券", "equity", "股票",
                    "fund", "基金", "bond market", "liquidity"],
    "政治、政策与法律": ["policy", "政策", "government", "政府", "ministry", "部委", "law", "法律",
                   "regulator", "监管机构", "election", "选举"],
    "国际关系与地缘政治": ["security", "安全", "conflict", "冲突", "united nations", "联合国",
                    "treaty", "条约", "alliance", "同盟", "border", "边境"],
    "能源、资源与生态环境": ["energy", "能源", "power", "电力", "climate", "气候", "environment",
                   "环境", "resource", "资源", "mining", "矿业"],
    "工程、制造与基础设施": ["engineering", "工程", "construction", "建设", "material", "材料",
                    "standard", "标准", "equipment", "装备", "transport", "交通"],
    "数学与基础科学": ["physics", "物理", "chemistry", "化学", "mathematics", "数学",
                  "astrophysics", "condensed matter", "algebra", "geometry"],
    "教育与社会发展": ["education", "教育", "student", "学生", "school", "学校", "university",
                  "大学", "learning", "培训"],
    "人口与社会趋势": ["population", "人口", "labour", "劳动力", "survey", "调查", "demograph",
                  "household", "家庭", "society", "社会"],
    "商业、产业与企业动态": ["company", "公司", "business", "企业", "industry", "产业", "investment",
                    "投资", "sales", "销售"],
    "人文、历史与文化": ["history", "历史", "culture", "文化", "literature", "文学", "philosoph",
                   "哲学", "heritage", "遗产", "art", "艺术"],
}
DOMAIN_WEAK: dict[str, list[str]] = {
    "信息技术与人工智能": ["ai", "技术", "technology", "digital", "数字"],
    "数学与基础科学": ["mathematics", "数学"],
    "人口与社会趋势": ["trend", "趋势"],
    "商业、产业与企业动态": ["trade", "贸易"],
}


def _score_domain(text: str, title: str) -> dict[str, float]:
    scores: dict[str, float] = {}
    tl = (title or "").lower()
    tx = (text or "").lower()
    for dom in DOMAIN_STRONG:
        sc = 0.0
        for w in DOMAIN_STRONG.get(dom, []):
            wl = w.lower()
            if wl in tl:
                sc += 4.0
            elif wl in tx:
                sc += 2.0
        for w in DOMAIN_MEDIUM.get(dom, []):
            wl = w.lower()
            if wl in tl:
                sc += 2.0
            elif wl in tx:
                sc += 1.0
        for w in DOMAIN_WEAK.get(dom, []):
            wl = w.lower()
            if wl in tl:
                sc += 1.0
            elif wl in tx:
                sc += 0.5
        if sc:
            scores[dom] = sc
    return scores


def infer_domain(title: str, body: str, *, publisher_domain: str | None,
                 channel_domain: str | None, source_tier: str | None = None
                 ) -> tuple[str | None, list[str], str, float, list[str]]:
    """按内容关键词推断领域（三级权重 + 机构领域作为先验，而不是替代）。

    返回 (primary_domain, secondary_domains, method, confidence, tags)
    method ∈ {content, inherited, unknown}

    要点：如果最终选中的领域**只是因为机构先验**才得分（内容侧 0 分），
    就明确标注为 inherited 并给低置信度 —— 不能把"继承"包装成"内容判定"。
    """
    title = title or ""
    text = title + "\n" + (body or "")[:5000]
    content_scores = _score_domain(text, title)          # 只看内容
    prior = publisher_domain or channel_domain
    scores = dict(content_scores)
    if prior in DOMAIN_STRONG:
        scores[prior] = scores.get(prior, 0.0) + 3.0   # 机构领域仅作中等先验
        # 实测：0→51.5%（内容判定占多数）、+6.0→54.0%（但 98.5% 退化为继承机构领域，
        # 违背"分类不能简单继承机构领域"的要求）、+3.0→两者折中
        # 实测（200 条独立评测集）：先验 0→51.5%、+6.0→54.0%、+9.0→53.0%
    tags: list[str] = []
    for dom in DOMAIN_STRONG:
        for w in (DOMAIN_STRONG[dom] + DOMAIN_MEDIUM[dom]):
            if w.lower() in text.lower() and w not in tags:
                tags.append(w)
        if len(tags) >= 8:
            break
    if not scores or max(scores.values()) < 3.0:
        inherit = prior
        if inherit:
            return inherit, [], "inherited", 0.25, tags[:6]
        return None, [], "unknown", 0.0, tags[:6]
    ranked = sorted(scores.items(), key=lambda x: -x[1])
    best_dom, best_score = ranked[0]
    # 内容侧完全没有该领域的证据 → 实质是继承
    if content_scores.get(best_dom, 0.0) <= 0.0:
        return best_dom, [], "inherited", 0.25, tags[:6]
    second_score = ranked[1][1] if len(ranked) > 1 else 0.0
    secondary = [d for d, sc in ranked[1:3] if sc >= max(3.0, best_score * 0.6)]
    total = sum(scores.values()) or 1.0
    margin = (best_score - second_score) / best_score if best_score else 0
    conf = min(1.0, 0.30 + 0.40 * (best_score / total) + min(0.25, best_score / 16) + 0.15 * margin)
    return best_dom, secondary, "content", round(conf, 2), tags[:6]


# ---------------------------------------------------------------- 首页准入
HOMEPAGE_MIN_GLOBAL = 62.0
HOMEPAGE_MIN_CONF = 0.5
HOMEPAGE_MIN_COMPLETE = 35.0
HOMEPAGE_MAX_ITEMS = 10
HOMEPAGE_PER_PUBLISHER = 2
HOMEPAGE_PER_DOMAIN = 3


def homepage_gate(candidates: list[dict], *, max_items: int = HOMEPAGE_MAX_ITEMS,
                  per_publisher: int = HOMEPAGE_PER_PUBLISHER,
                  per_domain: int = HOMEPAGE_PER_DOMAIN) -> dict:
    """
    candidates 每项至少包含：
      article_id, pub_id, publisher, primary_domain, value_tier, global_importance,
      confidence, completeness, time_state, published_at, relation_group, title/title_zh,
      duplicate_of
    返回 {"selected": [...], "rejected": [{id, reason}], "pending": [...], "stats": {...}}
    """
    selected, rejected, pending = [], [], []
    seen_groups: dict[str, int] = {}
    used_pub: dict[str, int] = {}
    used_dom: dict[str, int] = {}

    for c in candidates:
        cid = c.get("article_id")
        if c.get("duplicate_of"):
            rejected.append({"article_id": cid, "reason": "重复条目"})
            continue
        if c.get("time_state") == "BACKFILL":
            rejected.append({"article_id": cid, "reason": "历史补采，不进今日情报"})
            continue
        if c.get("time_state") in ("UNKNOWN_DATE", "FUTURE_DATE", "DATE_CONFLICT"):
            pending.append({**{k: c.get(k) for k in ("article_id", "title", "title_zh", "publisher",
                                                     "time_state")},
                            "reason": "时间状态异常，放入待判断区"})
            continue
        tier = c.get("value_tier")
        if tier == "U":
            pending.append({**{k: c.get(k) for k in ("article_id", "title", "title_zh", "publisher",
                                                     "time_state")},
                            "reason": "尚未判断（未分析或证据不足）"})
            continue
        if tier not in ("S", "A"):
            rejected.append({"article_id": cid, "reason": "层级不足（%s）" % tier})
            continue
        if (c.get("global_importance") or 0) < HOMEPAGE_MIN_GLOBAL:
            rejected.append({"article_id": cid, "reason": "全球重要性未达门槛"})
            continue
        if (c.get("confidence") or 0) < HOMEPAGE_MIN_CONF:
            rejected.append({"article_id": cid, "reason": "判断置信度不足"})
            continue
        if (c.get("completeness") or 0) < HOMEPAGE_MIN_COMPLETE:
            rejected.append({"article_id": cid, "reason": "信息完整性不足"})
            continue
        pid = c.get("pub_id") or "-"
        dom = c.get("primary_domain") or "-"
        if used_pub.get(pid, 0) >= per_publisher:
            rejected.append({"article_id": cid, "reason": "同机构占比超限"})
            continue
        if used_dom.get(dom, 0) >= per_domain:
            rejected.append({"article_id": cid, "reason": "同领域配额已满"})
            continue
        grp = c.get("relation_group")
        if grp and seen_groups.get(grp):
            rejected.append({"article_id": cid, "reason": "同一事件已入选（关联组 %s）" % grp})
            continue
        if len(selected) >= max_items:
            rejected.append({"article_id": cid, "reason": "超出首页条数上限"})
            continue
        selected.append(c)
        used_pub[pid] = used_pub.get(pid, 0) + 1
        used_dom[dom] = used_dom.get(dom, 0) + 1
        if grp:
            seen_groups[grp] = 1
    return {
        "selected": selected,
        "rejected": rejected,
        "pending": pending[:20],
        "stats": {
            "candidates": len(candidates),
            "selected": len(selected),
            "rejected": len(rejected),
            "pending": len(pending),
            "empty_reason": None if selected else
            ("没有达到 S/A 级门槛的信息" if candidates else "当前时间窗口内没有新信息"),
            "thresholds": {"global_importance": HOMEPAGE_MIN_GLOBAL,
                           "confidence": HOMEPAGE_MIN_CONF,
                           "completeness": HOMEPAGE_MIN_COMPLETE,
                           "max_items": max_items,
                           "per_publisher": per_publisher, "per_domain": per_domain},
        },
    }
