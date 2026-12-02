"""
signals/detector.py —— 去偏置弱信号候选检测引擎（Stage D §12.1–§12.3 & Gate Guardrails 1–6）

核心反偏置机制（Seven Debiasing Shields）：
  1. 严格时间门禁：仅允许 `published_at IS NOT NULL` 且 `published_at <= as_of` 的记录进入时间序列；
     LIVE 模式下近期窗口严格限定 `time_state IN ('NEW', 'UPDATED')`，隔离 `BACKFILL` 与 `UNKNOWN_DATE`；
     REPLAY 模式下严格屏蔽所有 `published_at > as_of`（及可选 `collected_at > as_of`）的未来数据，零未来泄漏。
  1b. 时钟真实性（v0.6.2 SIG-01）：LIVE 默认截止时间**取真实 UTC now**（`now=` 可注入测试时钟），
     绝不回退成库内 `MAX(published_at)`；REPLAY **必须显式**给出 `as_of`，缺参数直接 `ValueError`；
     数据停更时返回 `data_staleness`（采集停滞/缺少近期证据），不让历史材料伪装成"近期变化"。
  2. 主动搜索采样偏差隔离：`discovery_method != 'SUBSCRIPTION'`（如 `EVENT_SEARCH`）全部统计进
     `active_search_filtered_count`，绝不允许主动搜索抓取的密集网页自我印证成“新趋势”。
  3. 原始材料与转载去重：调用 `source_identity.count_independent_sources_for_articles()` 执行
     `(material_key × publisher_key)` 最大二分图匹配，同 DOI / arXiv / 电头通稿只算 1 个独立源。
  4. 单一机构刷屏抑制：计算发布机构香农熵 `publisher_entropy`，要求至少 `min_independent_sources >= 2`
     且跨不同发布机构（例如 Kubernetes v1.37 单站连发 16 篇博文或 Zenodo 批量上传全部被熵门禁拦截）。
  5. 新增订阅源体量归一化：按近期与基线窗口的活跃订阅材料总量做比率归一化，并对基线窗口零产出的“新接入信源”
     高占比候选施加折减惩罚。
  6. 泛化大词黑名单：拦截 `policy`/`art`/`security`/`cloud`/`机器学习` 等宽泛一级标签，只保留具体多词技术机制、
     专名协议/法案与多源实质事件簇。
  7. 诚实弃权机制（Explicit Abstention）：当窗口有效样本不足或无候选通过独立性门禁时，明确返回弃权原因，
     绝不为了凑数编造伪趋势。
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import re
import unicodedata

from ..db import raw_connect
from ..events import source_identity as si
from ..research import quote_verifier
from . import scoring

# 泛化一级大词黑名单（单看这些词永远不构成弱信号）
GENERIC_CONCEPT_STOPWORDS = {
    "art", "ai", "ml", "llm", "nlp", "cv", "it", "tech", "technology", "software", "hardware",
    "cloud", "data", "database", "security", "cybersecurity", "network", "system", "platform",
    "power", "energy", "environment", "climate", "health", "medical", "medicine", "biology",
    "science", "math", "mathematics", "physics", "chemistry", "research", "study", "paper",
    "policy", "law", "legal", "regulation", "government", "politics", "election", "diplomacy",
    "economy", "economic", "finance", "financial", "bank", "banking", "market", "markets",
    "fund", "funding", "investment", "business", "company", "enterprise", "industry", "trade",
    "factory", "manufacturing", "construction", "infrastructure", "transport", "education",
    "resource", "standard", "material", "cell", "developer", "engineering", "model", "models",
    "release", "update", "report", "announcement", "global", "world", "china", "usa", "eu", "uk",
    "open", "source", "opensource", "community", "project", "tool", "tools", "service", "services",
    "人工智能", "机器学习", "深度学习", "大模型", "大语言模型", "自然语言处理", "计算机视觉", "强化学习", "联邦学习", "知识图谱",
    "软件", "硬件", "云计算", "数据", "开放数据", "数据与代码", "结构化数据", "安全", "网络安全", "信息安全", "数据安全",
    "基准测试", "开源社区", "开源软件", "漏洞修复", "数字化转型",
    "能源", "环境", "气候", "气候变化", "可再生能源", "电动汽车", "土地利用", "生物多样性", "遗传多样性", "可持续发展",
    "医疗", "健康", "公共卫生", "全球卫生", "生物", "科学", "基础科学", "神经科学", "研究", "论文", "报告",
    "混合方法研究", "横断面研究", "时间序列分析", "定性研究", "定量研究", "文献综述", "系统综述", "荟萃分析",
    "临床试验", "随机对照试验", "队列研究", "体外实验", "小鼠模型", "wistar大鼠", "大肠杆菌", "转录组学", "蛋白质组学", "基因组学",
    "政策", "法律", "法规", "监管", "政府", "政治", "经济", "金融", "银行", "市场", "资本市场", "货币政策", "财政政策",
    "投资", "融资", "商业", "产业", "企业", "制造", "基建", "教育", "高等教育", "职业教育", "社会", "道路安全", "道路安全统计",
    "官方统计", "统计公报", "年度报告", "季度报告", "国际关系", "地缘政治", "国际贸易", "供应链", "俄乌战争", "中东局势",
    "large language models", "large language model", "open data", "data and code", "mixed methods",
    "cross-sectional study", "time series analysis", "climate change", "public health", "global health",
    "road safety", "open source", "machine learning", "deep learning", "artificial intelligence",
    "official statistics", "electric vehicles", "monetary policy", "biodiversity", "genetic diversity",
}

# 跨 12 领域的结构化早期机制探测器（每项均要求具体的技术/政策/科学复合锚点词边界命中）
STRUCTURAL_SIGNAL_PROBES = [
    {
        "key": "probe:agentic_governance_conformance",
        "title": "智能体互操作规范、一致性认证与企业级访问治理浮现",
        "kind": "EARLY_TECH_SHIFT",
        "default_domain": "信息技术与人工智能",
        "pattern": re.compile(
            r"(?:\b(?:agentic\s+ai|ai\s+agents?|ai\s+conformance|agent\s+traffic|model\s+context\s+protocol|"
            r"autonomous\s+agents?|personal\s+agents?)\b|智能体(?:治理|规范|一致性|访问控制|协议))",
            re.I,
        ),
        "why_important": "多类基础设施方（云厂商、开源编排社区与监管沙盒）同步从“大模型对话”转向“智能体行为边界、流量识别与一致性标准”，预示企业部署进入制度化接口阶段。",
    },
    {
        "key": "probe:runtime_vuln_exploit_triage",
        "title": "运行时上下文漏洞优先级重排与新型远程执行链防御",
        "kind": "EARLY_TECH_SHIFT",
        "default_domain": "信息技术与人工智能",
        "pattern": re.compile(
            r"(?:\b(?:cve-202\d-\d+|java4shell|phpaftershell|vulnerability\s+prioriti[sz]ation|"
            r"reachability\s+analysis|runtime\s+security|waf\s+helps?\s+protect|zero-day\s+exploitation)\b|"
            r"漏洞(?:优先级|可达性|运行时)|远程代码执行)",
            re.I,
        ),
        "why_important": "安全团队与云基础设施提供商开始用运行时可达性替代静态 CVSS 评分，应对高频新型应用层漏洞利用链。",
    },
    {
        "key": "probe:trade_301_services_regulation",
        "title": "WTO 服务贸易国内规制生效与双边 301 关税豁免重构并行",
        "kind": "REGULATORY_PRECURSOR",
        "default_domain": "政治、政策与法律",
        "pattern": re.compile(
            r"(?:\b(?:section\s+301|services\s+domestic\s+regulation|tariff\s+rate\s+quota|"
            r"trade\s+facilitation\s+measures|g20\s+trade\s+monitoring)\b|"
            r"服务贸易国内规制|301(?:调查|措施|行动)|关税配额|贸易限制措施)",
            re.I,
        ),
        "why_important": "多边服务贸易许可简化纪律落地与单边 301 条款行业调整同时推进，直接影响跨境合规成本与航空/农产品/数字服务供应链。",
    },
    {
        "key": "probe:financial_cyber_operational_resilience",
        "title": "央行与金融监管机构密集收紧运营韧性、支付清算与网络风险指引",
        "kind": "REGULATORY_PRECURSOR",
        "default_domain": "经济、金融与资本市场",
        "pattern": re.compile(
            r"(?:\b(?:operational\s+resilience|cyber\s+resilience|critical\s+third\s+parties|"
            r"rtgs\s+chaps|financial\s+stability.*cyber)\b|"
            r"运营韧性|网络风险与韧性|关键第三方服务|金融基础设施韧性)",
            re.I,
        ),
        "why_important": "多家央行与金融行为监管局将金融科技与云外包纳入关键运营韧性硬约束，催生金融机构合规审计与容灾架构升级需求。",
    },
    {
        "key": "probe:physics_informed_scientific_ai",
        "title": "物理一致性约束与小模型引导在混沌系统、材料及自动科学发现中的收敛",
        "kind": "CROSS_DOMAIN_CONVERGENCE",
        "default_domain": "数学与基础科学",
        "pattern": re.compile(
            r"(?:\b(?:physically\s+consistent\s+ai|chaotic\s+systems|metamaterials|"
            r"crystal\s+structure.*ai|automated\s+mathematical\s+discovery|patternminer|"
            r"foundation\s+models?\s+for\s+(?:materials|physics|molecular))\b|"
            r"物理一致性|超材料|自动数学发现|分子动力学模拟)",
            re.I,
        ),
        "why_important": "科研机构正将硬物理守恒律与搜索引导嵌入紧凑模型，降低材料筛选、流体/混沌模拟与定理发现对纯暴力算力的依赖。",
    },
    {
        "key": "probe:open_table_lakehouse_migration",
        "title": "云原生对象存储原生集成 Apache Iceberg 与存量数仓表自动演进",
        "kind": "CROSS_INST_ADOPTION",
        "default_domain": "工程、制造与基础设施",
        "pattern": re.compile(
            r"(?:\b(?:apache\s+iceberg|s3\s+tables|hive\s+tables?\s+to\s+iceberg|"
            r"open\s+table\s+format|lakehouse\s+migration)\b|"
            r"Iceberg.*迁移|开放表格式|湖仓一体)",
            re.I,
        ),
        "why_important": "头部云厂商与开源社区围绕开放表格式（Iceberg）打通对象存储零拷贝托管迁移，降低企业脱离封闭数仓的数据工程阻力。",
    },
    {
        "key": "probe:noncontact_sensing_soft_medtech",
        "title": "无接触超声成像、软体微型医疗机器人与临床精准传感突破",
        "kind": "EARLY_TECH_SHIFT",
        "default_domain": "生命科学与医疗健康",
        "pattern": re.compile(
            r"(?:\b(?:ultrasound\s+imaging\s+without|laser\s+ultrasound|soft\s+robot.*(?:intestine|diagnos|medical)|"
            r"wearable\s+ultrasound|biomarker\s+biosensor)\b|"
            r"无接触超声|软体机器人.*诊断|可穿戴超声)",
            re.I,
        ),
        "why_important": "工程学材料创新向临床内镜与无创影像渗透，为基层筛查、微创介入和居家连续监测提供新硬件路径。",
    },
    {
        "key": "probe:subnational_climate_grid_transition",
        "title": "全球气候谈判分歧下地方政府履约机制与电网清洁灵活性调度提速",
        "kind": "POLICY_STD_CLUSTER",
        "default_domain": "能源、资源与生态环境",
        "pattern": re.compile(
            r"(?:\b(?:cop3\d|subnational\s+climate|grid\s+flexibility|renewable\s+curtailment|"
            r"carbon\s+border|battery\s+storage\s+dispatch)\b|"
            r"COP31|气候措施|电网灵活性|储能调度|碳边境)",
            re.I,
        ),
        "why_important": "在国家级气候承诺承压背景下，州/省级政府与电力运营商转向务实的储能并网与碳核算细则。",
    },
    {
        "key": "probe:coding_agents_repo_automation",
        "title": "仓库级编码智能体（Coding Agents）、自动化评测沙盒与安全隔离机制升温",
        "kind": "EARLY_TECH_SHIFT",
        "default_domain": "信息技术与人工智能",
        "pattern": re.compile(
            r"(?:\b(?:coding\s+agents?|software\s+engineering\s+agents?|swe-bench|repo-level\s+agent|"
            r"claude\s+code|codex\s+cli|autonomous\s+coding)\b|"
            r"编码代理|代码智能体|仓库级代码生成)",
            re.I,
        ),
        "why_important": "研发工具链从单文件代码补全转向具备沙盒执行、跨文件重构与端到端补丁验证能力的仓库级智能体。",
    },
    {
        "key": "probe:open_scientific_reproducibility_governance",
        "title": "科研开放数据溯源、可复现评测基准与防污染审计协议跨学科收敛",
        "kind": "CROSS_INST_ADOPTION",
        "default_domain": "数学与基础科学",
        "pattern": re.compile(
            r"(?:\b(?:benchmark\s+contamination|reproducib(?:le|ility)\s+benchmark|data\s+provenance|"
            r"fair\s+data\s+principles|open\s+science\s+mandate|replication\s+crisis)\b|"
            r"可复现基准|评测数据污染|开放科学数据治理)",
            re.I,
        ),
        "why_important": "学术期刊、资助机构与 AI 评测社区同步强化数据溯源与防泄漏审计要求，重塑科研成果发表与模型基准公信力。",
    },
    {
        "key": "probe:biomolecular_structure_generative_design",
        "title": "生物大分子结构预测（AlphaFold 3 等）与从头蛋白质/小分子生成设计耦合",
        "kind": "CROSS_DOMAIN_CONVERGENCE",
        "default_domain": "生命科学与医疗健康",
        "pattern": re.compile(
            r"(?:\b(?:alphafold\s*3|de\s+novo\s+protein\s+design|biomolecular\s+interaction|"
            r"generative\s+molecular\s+design|protein-ligand\s+complex)\b|"
            r"AlphaFold\s*3|从头蛋白质设计|生物分子互作预测)",
            re.I,
        ),
        "why_important": "高精度复合物结构预测与生成式分子设计工具链打通，显著缩短靶点筛选与湿实验验证前期的设计周期。",
    },
]

_METRIC_OR_REG_RE = re.compile(
    r"(?:\b\d+(?:\.\d+)?%|\b\d+\s*(?:bps|basis\s+points|nm|gbps|mw|gw|ms|x)\b|"
    r"\b(?:cve-\d{4}-\d+|iso\s*\d+|iec\s*\d+|rfc\s*\d+|section\s+\d+)\b|"
    r"第\s*\d+\s*条|\d+(?:\.\d+)?%|生效|征求意见)",
    re.I,
)
_SENT_SPLIT_RE = re.compile(r"(?<=[.!?。！？；;\n])\s+|\n{2,}")



def _independence_key(rec: dict, aid: int) -> tuple[str, bool]:
    """把一条文章的"发布者身份"折算成独立性键（供 publisher_entropy / 独立信源计数）。

    规则与 `events/source_identity.py`、`registry/service.independence_summary` 一致，
    全部由 `identity_service.resolver.resolve_independence()` 给出，**本函数不自定义规则**：
      * 独立角色 → `ORG:<organization_id>`（同机构多栏目/多语言 = 1）
      * 索引/聚合/镜像/转载 → `GROUP:<group>`（同组只算一次）
      * 机构未知（v0.5 老文章）→ `LEGACY:<pub_id>`，并标 uncertain（不猜成 primary）
    """
    try:
        from ..identity_service import resolver as _resolver
    except Exception:  # noqa: BLE001 - 身份服务缺失时退化为旧行为，不炸整个扫描
        return (rec.get("pub_id") or rec.get("pub_name") or f"PUB:{aid}"), True
    pub_id = rec.get("pub_id")
    org = rec.get("rs_org")
    if org:
        res = _resolver.resolve_independence(
            organization_id=org, publisher_role=rec.get("rs_role"),
            source_group_id=rec.get("rs_group"), fallback_key=rec.get("rs_sid"))
        return res.key, bool(getattr(res, "uncertain", False))
    return (f"LEGACY:{pub_id}" if pub_id else f"PUB:{aid}"), True


def _parse_dt(val: str | datetime | None) -> datetime | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.astimezone(timezone.utc).replace(tzinfo=None) if val.tzinfo else val
    s = str(val).strip()
    if not s:
        return None
    s_norm = s.replace("Z", "").replace("T", " ")
    if "+" in s_norm[10:]:
        s_norm = s_norm[:19]
    try:
        return datetime.fromisoformat(s_norm[:19])
    except ValueError:
        try:
            return datetime.strptime(s_norm[:10], "%Y-%m-%d")
        except ValueError:
            return None


def utc_now() -> datetime:
    """真实 UTC now（naive，与库内 `published_at` 的存储口径一致）。

    v0.6.2 SIG-01：LIVE 默认截止时间只能来自真实时钟，绝不能回退为库内最新发布日期。
    """
    return datetime.now(timezone.utc).replace(tzinfo=None)


def resolve_clock(now: datetime | str | None = None) -> datetime:
    """解析注入时钟：支持 datetime / ISO 字符串 / 返回 datetime 的可调用对象（clock 依赖）。"""
    if now is None:
        return utc_now()
    raw = now() if callable(now) else now
    dt = _parse_dt(raw)
    if dt is None:
        raise ValueError(f"非法时钟注入值 {raw!r}：需 datetime、ISO 时间字符串或返回 datetime 的可调用对象。")
    return dt


def _norm_concept(raw: str) -> str:
    s = unicodedata.normalize("NFKC", raw or "").strip()
    s = re.sub(r"\s+", " ", s)
    return s


def _is_specific_concept(raw: str) -> bool:
    """严格过滤单字泛词：英文要求 >=2 词（或含数字/连字符专名且长度>=5），中文要求 >=4 字且不在泛词表。"""
    c = _norm_concept(raw)
    if not c or len(c) < 4 or len(c) > 64:
        return False
    low = c.lower()
    if low in GENERIC_CONCEPT_STOPWORDS:
        return False
    # 纯日期或纯数字排除
    if re.fullmatch(r"[\d\s\-./:年月日%]+", low):
        return False
    has_cjk = bool(re.search(r"[\u4e00-\u9fff]", c))
    if has_cjk:
        cjk_chars = re.findall(r"[\u4e00-\u9fff]", c)
        if len(cjk_chars) < 4 and not re.search(r"[A-Za-z0-9]{2,}", c):
            return False
        return True
    words = [w for w in re.split(r"[\s/_]+", low) if w]
    if len(words) >= 2:
        non_stop = [w for w in words if w not in GENERIC_CONCEPT_STOPWORDS and len(w) >= 2]
        return len(non_stop) >= 1 and len(low) >= 6
    # 单词专名：如 "metamaterials", "patternminer", "java4shell", "qualiopi", "cve-2026-..."
    if re.search(r"\d", low) or "-" in low or len(low) >= 9:
        return low not in GENERIC_CONCEPT_STOPWORDS
    return False


def _shannon_entropy(counts: Counter) -> float:
    total = sum(counts.values())
    if total <= 0 or len(counts) <= 1:
        return 0.0
    ent = 0.0
    for c in counts.values():
        if c > 0:
            p = c / total
            ent -= p * math.log(p)
    return round(ent, 4)


def _extract_verified_quote(clean_content: str | None, keywords: list[str]) -> dict:
    """从原文正文中抽取包含信号核心线索词的真实原句，并通过 `quote_verifier.verify_quote` 严格校验字符偏移。"""
    body = (clean_content or "").strip()
    if len(body) < 40:
        return {"quote_verified": False, "snippet": None, "char_start": None, "char_end": None}

    sents = [s.strip() for s in _SENT_SPLIT_RE.split(body) if 24 <= len(s.strip()) <= 360]
    if not sents:
        cand = body[:220].strip()
        sents = [cand] if len(cand) >= 24 else []

    kw_low = [k.lower() for k in keywords if k and len(k) >= 2]
    chosen = None
    for s in sents:
        sl = s.lower()
        if any(k in sl for k in kw_low):
            chosen = s
            break
    if chosen is None and sents:
        chosen = sents[0]
    if not chosen:
        return {"quote_verified": False, "snippet": None, "char_start": None, "char_end": None}

    vq = quote_verifier.verify_quote(chosen, None, body)
    if vq.get("quote_verified") and vq.get("snippet"):
        return vq
    return {"quote_verified": False, "snippet": None, "char_start": None, "char_end": None}


def _compute_data_staleness(
    con,
    *,
    as_of_dt: datetime,
    as_of_source: str,
    recent_start: datetime,
    recent_eligible_articles: int,
    staleness_days: int,
) -> dict:
    """如实计算数据新鲜度：最新发布日期 / 距截止天数 / 是否采集停滞（v0.6.2 SIG-01）。

    设计纪律：数据停更 **不得** 反向把 `as_of` 拖回历史，也不得把历史材料判定为"近期变化"，
    只在返回结构里如实标注"采集停滞 / 缺少近期证据"，把解释权交给前端与研究流程。
    """
    row = con.execute(
        "SELECT MAX(published_at), MAX(collected_at) FROM articles "
        "WHERE published_at IS NOT NULL AND COALESCE(time_state,'') <> 'FUTURE_DATE'"
    ).fetchone()
    latest_pub = _parse_dt(row[0]) if row else None
    latest_col = _parse_dt(row[1]) if row else None
    days_since = None
    if latest_pub is not None:
        days_since = max(0, (as_of_dt - latest_pub).days)
    threshold = max(1, int(staleness_days))
    stalled = latest_pub is None or (days_since is not None and days_since > threshold)
    has_recent = int(recent_eligible_articles or 0) > 0
    if stalled:
        note = (
            f"采集停滞/缺少近期证据：库内最新材料发布于 {latest_pub.isoformat(sep=' ') if latest_pub else '无'}"
            f"（距截止时间 {days_since if days_since is not None else '未知'} 天 > 阈值 {threshold} 天），"
            f"近期窗口（{recent_start.strftime('%Y-%m-%d')} 起）内有效材料 {int(recent_eligible_articles or 0)} 份；"
            "系统不会把历史材料判定为近期变化，也不会回退截止时间来制造实时信号。"
        )
    else:
        note = (
            f"存在近期证据：库内最新材料发布于 {latest_pub.isoformat(sep=' ') if latest_pub else '无'}"
            f"（距截止时间 {days_since} 天 ≤ 阈值 {threshold} 天），"
            f"近期窗口内有效材料 {int(recent_eligible_articles or 0)} 份。"
        )
    return {
        "as_of": as_of_dt.isoformat(sep=" "),
        "as_of_source": as_of_source,
        "latest_published_at": latest_pub.isoformat(sep=" ") if latest_pub else None,
        "latest_collected_at": latest_col.isoformat(sep=" ") if latest_col else None,
        "days_since_latest_publication": days_since,
        "stale_threshold_days": threshold,
        "collection_stalled": bool(stalled),
        "has_recent_evidence": has_recent,
        "note": note,
    }


def detect_candidates(
    *,
    as_of: datetime | None = None,
    now: datetime | str | None = None,
    recent_days: int = 7,
    baseline_days: int = 28,
    discovery_mode: str = "LIVE",
    domain_filter: str | None = None,
    min_independent_sources: int = 2,
    strict_collected: bool = False,
    limit: int = 20,
    staleness_days: int = 30,
    future_tolerance_hours: float = 12.0,
) -> dict:
    """执行去偏置弱信号检测（兼容 LIVE 实时库与 REPLAY 历史截止时间回放）。

    时钟语义（v0.6.2 SIG-01 修复）：
      · `as_of` 显式给出：以该时刻为截止（REPLAY 语义），不做任何回退推断；
      · `as_of` 缺省 + `discovery_mode="LIVE"`：截止时间 = **真实 UTC now**（或 `now=` 注入的测试时钟），
        绝不再使用 `MAX(published_at)` 回退到历史，因此"旧库无新料"只会得到 0 条实时信号；
      · `as_of` 缺省 + `discovery_mode="REPLAY"`：直接 `ValueError`（REPLAY 必须显式指定历史窗口，禁止猜测）。
    返回结构中含 `data_staleness`（采集停滞 / 缺少近期证据），供前端如实呈现数据新鲜度。
    """
    con = raw_connect()
    try:
        mode = (discovery_mode or "LIVE").upper()
        now_dt = resolve_clock(now)
        if as_of is not None:
            parsed_as_of = _parse_dt(as_of)
            if parsed_as_of is None:
                raise ValueError(f"非法 as_of={as_of!r}：需可解析的 datetime / ISO 时间字符串。")
            as_of_dt = parsed_as_of
            as_of_source = "REPLAY_EXPLICIT" if mode == "REPLAY" else "EXPLICIT"
        elif mode == "REPLAY":
            raise ValueError(
                "REPLAY 模式必须显式提供历史截止时间 as_of=...："
                "禁止依据数据库最新发布日期自动推断回放窗口（v0.6.2 SIG-01）。"
            )
        else:
            as_of_dt = now_dt
            as_of_source = "REAL_NOW"

        # 未来数据容忍窗口：仅 LIVE 真实时钟生效（容忍 ≤12h 的时区/发布提前偏差），
        # REPLAY / 显式截止时间一律 0 容忍，保证零未来泄漏。
        tol = timedelta(hours=max(0.0, float(future_tolerance_hours))) if as_of_source == "REAL_NOW" else timedelta(0)
        window_end_dt = as_of_dt + tol

        recent_start = as_of_dt - timedelta(days=max(1, int(recent_days)))
        baseline_start = recent_start - timedelta(days=max(7, int(baseline_days)))

        # 统计被门禁拦截的偏置样本数（完全透明可审计）
        telemetry = {
            "as_of": as_of_dt.isoformat(sep=" "),
            "as_of_source": as_of_source,
            "now": now_dt.isoformat(sep=" "),
            "window_end": window_end_dt.isoformat(sep=" "),
            "future_tolerance_hours": round(tol.total_seconds() / 3600.0, 2),
            "recent_start": recent_start.isoformat(sep=" "),
            "baseline_start": baseline_start.isoformat(sep=" "),
            "discovery_mode": discovery_mode,
            "strict_collected": strict_collected,
            "unknown_date_filtered": 0,
            "future_after_cutoff_masked": 0,
            "active_search_filtered": 0,
            "backfill_recent_filtered": 0,
            "marketing_or_dup_filtered": 0,
            "single_source_bursts_suppressed": 0,
        }

        # v0.6.2（ID-03 收尾）：只有库里有 registry_sources 时才 JOIN 机构/角色，
        # 否则（v0.5 最小夹具库）退回旧口径并把独立性标为不确定——不能因为缺表就崩。
        _has_registry = con.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='registry_sources'"
        ).fetchone() is not None
        article_columns = {row[1] for row in con.execute("PRAGMA table_info(articles)")}
        _extra_cols = ", a.source_metadata" if "source_metadata" in article_columns else ", NULL AS source_metadata"
        _extra_cols += ", a.original_url" if "original_url" in article_columns else ", NULL AS original_url"
        _extra_join = ""
        from ..events import source_identity as article_identity
        identity_lookup = article_identity._load_registry(connection=con)
        all_rows = con.execute("""            SELECT a.article_id, a.pub_id, p.name AS pub_name, p.type AS pub_type,
                   a.source_tier, a.value_tier, a.primary_domain, a.secondary_domains,
                   a.content_kind, a.published_at, a.collected_at, a.time_state,
                   a.discovery_method, a.duplicate_of, a.source_identity,
                   a.original_title, a.title_zh, a.summary_zh,
                   substr(COALESCE(a.clean_content, ''), 1, 2400) AS clean_body,
                   a.topic_tags,
                   aa.entities AS aa_entities, aa.topics AS aa_topics""" + _extra_cols + """
            FROM articles a
            LEFT JOIN publisher p ON p.pub_id = a.pub_id
            LEFT JOIN article_analysis aa ON aa.article_id = a.article_id""" + _extra_join + """
        """).fetchall()

        # 文章关联的已聚类事件与主张（仅引用窗口内可见文章关联的事件）
        ea_rows = con.execute("""
            SELECT ea.article_id, ea.event_id, e.title_zh, e.event_type, e.event_status
            FROM event_articles ea
            JOIN events e ON e.event_id = ea.event_id
            WHERE COALESCE(e.merged_into, '') = ''
        """).fetchall()
        art_to_events: dict[int, list[dict]] = defaultdict(list)
        for aid, eid, etitle, etype, estatus in ea_rows:
            art_to_events[int(aid)].append({
                "event_id": eid,
                "title_zh": etitle,
                "event_type": etype,
                "event_status": estatus,
            })

        claim_rows = con.execute("""
            SELECT id, event_id, claim_text, status, support_article_ids
            FROM event_claims
        """).fetchall()
        event_to_claims: dict[str, list[dict]] = defaultdict(list)
        for cid, eid, ctext, cstatus, sup_json in claim_rows:
            sup_ids: list = []
            if sup_json:
                try:
                    parsed = json.loads(sup_json) if isinstance(sup_json, str) else sup_json
                    sup_ids = list(parsed) if isinstance(parsed, (list, tuple)) else []
                except Exception:  # noqa: BLE001
                    sup_ids = []
            event_to_claims[str(eid)].append({
                "claim_id": int(cid),
                "text": ctext,
                "status": cstatus,
                "support_article_ids": [int(x) for x in sup_ids if x is not None and str(x).isdigit()],
            })

        topic_rows = con.execute("SELECT id, name, include_keywords FROM topics WHERE enabled = 1").fetchall()
        user_topics = []
        for tid, tname, inc_json in topic_rows:
            kws: list = []
            if inc_json:
                try:
                    parsed_kw = json.loads(inc_json) if isinstance(inc_json, str) else inc_json
                    kws = list(parsed_kw) if isinstance(parsed_kw, (list, tuple)) else []
                except Exception:  # noqa: BLE001
                    kws = []
            user_topics.append({"id": int(tid), "name": tname, "keywords": [str(k).lower() for k in kws if k]})

        entity_rows = con.execute("SELECT entity_id, name FROM entities").fetchall()
        entity_name_to_id = {str(nm).strip().lower(): str(eid) for eid, nm in entity_rows if nm}

        recent_arts: list[dict] = []
        baseline_arts: list[dict] = []

        seen_aids: set[int] = set()
        for r in all_rows:
            aid = int(r["article_id"])
            if aid in seen_aids:
                continue
            seen_aids.add(aid)

            if r["duplicate_of"] is not None or (r["content_kind"] or "").upper() in ("MARKETING", "EVENT_PROMO") or (r["value_tier"] or "") == "D":
                telemetry["marketing_or_dup_filtered"] += 1
                continue

            disc = (r["discovery_method"] or "SUBSCRIPTION").upper()
            if disc != "SUBSCRIPTION":
                telemetry["active_search_filtered"] += 1
                continue

            pub_dt = _parse_dt(r["published_at"])
            col_dt = _parse_dt(r["collected_at"])
            tstate = (r["time_state"] or "").upper()

            if pub_dt is None or tstate == "UNKNOWN_DATE":
                telemetry["unknown_date_filtered"] += 1
                continue

            # 零未来泄漏硬门禁：发布时间（以及 strict_collected 模式下的采集时间）不得晚于窗口截止
            if pub_dt > window_end_dt or (strict_collected and col_dt is not None and col_dt > window_end_dt):
                telemetry["future_after_cutoff_masked"] += 1
                continue

            if tstate == "FUTURE_DATE":
                continue

            if domain_filter and (r["primary_domain"] or "") != domain_filter:
                continue

            rec = dict(r)
            rec["pub_dt"] = pub_dt
            rec["mat_key"] = rec["source_identity"] or f"AID:{aid}"
            # v0.6.2（ID-03 收尾）：独立性/熵口径统一走 identity_service，不再直接用 pub_id。
            from types import SimpleNamespace
            # Resolve exactly the same article provenance used by event counting.
            metadata = rec.get("source_metadata")
            if isinstance(metadata, str):
                try:
                    metadata = json.loads(metadata)
                except (ValueError, TypeError):
                    metadata = None
            identity_article = SimpleNamespace(article_id=aid, pub_id=rec.get("pub_id"), original_url=rec.get("original_url"),
                                               discovery_method=rec.get("discovery_method"), source_metadata=metadata)
            from ..material_evidence import classify_material
            mat = classify_material(identity_article)
            rec['material_role'] = mat['role']
            rec['is_primary_material'] = mat['is_primary']
            rec['is_analysis_material'] = mat['is_analysis']
            rec['is_unknown_material'] = mat['is_unknown']
            resolved = article_identity.independence_of_article(identity_article, lookup=identity_lookup)
            rec["pub_key"], rec["indep_uncertain"] = resolved.key, resolved.uncertain
            if not resolved.independent or resolved.uncertain:
                continue

            if recent_start < pub_dt <= window_end_dt:
                # LIVE 模式下额外检查 time_state：BACKFILL 补采旧闻不得冒充今日/近期新趋势
                if discovery_mode.upper() == "LIVE" and tstate == "BACKFILL":
                    telemetry["backfill_recent_filtered"] += 1
                    continue
                recent_arts.append(rec)
            elif baseline_start < pub_dt <= recent_start:
                baseline_arts.append(rec)

        recent_total_mats = len({a["mat_key"] for a in recent_arts})
        baseline_total_mats = len({a["mat_key"] for a in baseline_arts})
        baseline_pubs = {a["pub_key"] for a in baseline_arts}

        telemetry["recent_eligible_articles"] = len(recent_arts)
        telemetry["recent_distinct_materials"] = recent_total_mats
        telemetry["baseline_eligible_articles"] = len(baseline_arts)
        telemetry["baseline_distinct_materials"] = baseline_total_mats

        data_staleness = _compute_data_staleness(
            con,
            as_of_dt=as_of_dt,
            as_of_source=as_of_source,
            recent_start=recent_start,
            recent_eligible_articles=len(recent_arts),
            staleness_days=staleness_days,
        )
        telemetry["data_staleness_days"] = data_staleness["days_since_latest_publication"]
        telemetry["collection_stalled"] = data_staleness["collection_stalled"]

        if recent_total_mats < 6:
            stale_suffix = ""
            if data_staleness["collection_stalled"]:
                stale_suffix = " " + data_staleness["note"]
            return {
                "ok": True,
                "abstained": True,
                "abstain_reason": (
                    f"近期窗口有效订阅材料仅 {recent_total_mats} 份（低于最低统计门槛 6 份），"
                    "系统遵循诚实弃权原则，拒绝在稀疏样本上强行生成趋势信号。" + stale_suffix
                ),
                "candidates": [],
                "suppressed_examples": [],
                "telemetry": telemetry,
                "data_staleness": data_staleness,
            }

        # 提取每篇文章对应的具体候选概念键
        def _concepts_for_article(a: dict) -> list[tuple[str, str, str, str | None, list[str]]]:
            """返回 [(concept_key, display_title, signal_kind, why_important, anchor_keywords)]"""
            found: list[tuple[str, str, str, str | None, list[str]]] = []
            text_blob = " ".join([
                a.get("original_title") or "",
                a.get("title_zh") or "",
                a.get("summary_zh") or "",
                (a.get("clean_body") or "")[:900],
            ])

            # 通道 A：结构化跨领域机制探针
            for probe in STRUCTURAL_SIGNAL_PROBES:
                m = probe["pattern"].search(text_blob)
                if m:
                    matched_term = m.group(0).strip()
                    found.append((
                        probe["key"],
                        probe["title"],
                        probe["kind"],
                        probe["why_important"],
                        [matched_term],
                    ))

            # 通道 B：AI 分析抽取的具体多词实体与专名主题（严格过 _is_specific_concept）
            specific_terms: list[str] = []
            for raw_json in (a.get("aa_entities"), a.get("aa_topics")):
                if not raw_json:
                    continue
                try:
                    arr = json.loads(raw_json) if isinstance(raw_json, str) else raw_json
                    if isinstance(arr, list):
                        for item in arr:
                            nm = item.get("name") if isinstance(item, dict) else str(item)
                            nm = _norm_concept(str(nm or ""))
                            if _is_specific_concept(nm):
                                specific_terms.append(nm)
                except Exception:  # noqa: BLE001
                    pass

            seen_c: set[str] = set()
            for term in specific_terms[:6]:
                ckey = "concept:" + term.lower()
                if ckey in seen_c:
                    continue
                seen_c.add(ckey)
                kind = (
                    "REGULATORY_PRECURSOR"
                    if (a.get("content_kind") == "POLICY" or a.get("primary_domain") == "政治、政策与法律")
                    else "NEW_ENTITY_TERM"
                )
                found.append((ckey, f"「{term}」跨信源早期异动", kind, None, [term]))

            return found

        recent_buckets: dict[str, list[dict]] = defaultdict(list)
        baseline_buckets: dict[str, list[dict]] = defaultdict(list)
        concept_meta: dict[str, dict] = {}
        concept_kws: dict[str, set[str]] = defaultdict(set)

        for a in recent_arts:
            for ckey, ctitle, ckind, cwhy, kws in _concepts_for_article(a):
                recent_buckets[ckey].append(a)
                if ckey not in concept_meta:
                    concept_meta[ckey] = {"title": ctitle, "kind": ckind, "why": cwhy}
                concept_kws[ckey].update(kws)

        for a in baseline_arts:
            for ckey, ctitle, ckind, cwhy, kws in _concepts_for_article(a):
                if ckey in recent_buckets:
                    baseline_buckets[ckey].append(a)

        suppressed_examples: list[dict] = []
        candidates: list[dict] = []

        for ckey, r_arts in recent_buckets.items():
            raw_mentions = len(r_arts)
            if raw_mentions < 2:
                continue

            aid_list = [int(x["article_id"]) for x in r_arts]
            identities = si.count_independent_detail(aid_list)
            ind_sources = identities["independent_source_count"]
            distinct_mats = len({x["mat_key"] for x in r_arts})
            primary_mats = len({x['mat_key'] for x in r_arts if x['is_primary_material']})
            analysis_mats = len({x['mat_key'] for x in r_arts if x.get('is_analysis_material')})
            unknown_mats = len({x['mat_key'] for x in r_arts if x.get('is_unknown_material')})
            reprint_filtered = max(0, raw_mentions - distinct_mats)

            pub_Counter = Counter(x["pub_key"] for x in r_arts)
            pub_entropy = _shannon_entropy(pub_Counter)

            # 单一机构刷屏 / 转载假热点硬拦截（并记录真实抑制案例供回放报告审计！）
            if ind_sources < min_independent_sources or pub_entropy < 0.45:
                telemetry["single_source_bursts_suppressed"] += 1
                if raw_mentions >= 3 and len(suppressed_examples) < 8:
                    top_pub_id = pub_Counter.most_common(1)[0][0]
                    top_pub_name = next((x["pub_name"] for x in r_arts if x["pub_key"] == top_pub_id), top_pub_id)
                    suppressed_examples.append({
                        "concept_key": ckey,
                        "title": concept_meta[ckey]["title"],
                        "raw_mentions": raw_mentions,
                        "independent_source_count": ind_sources,
                        "publisher_entropy": pub_entropy,
                        "dominant_publisher": top_pub_name,
                        "reason": (
                            f"原始提及 {raw_mentions} 篇，但二分图独立信源仅 {ind_sources} 个"
                            f"（主导源：{top_pub_name}，熵={pub_entropy:.2f}），判定为单机构集中发布或同源转载，已自动抑制。"
                        ),
                    })
                continue

            b_arts = baseline_buckets.get(ckey, [])
            b_mats = len({x["mat_key"] for x in b_arts})

            # 经活跃订阅源总量归一化后的频率对比
            r_rate = distinct_mats / max(1, recent_total_mats)
            b_rate = b_mats / max(1, baseline_total_mats) if baseline_total_mats >= 10 else 0.0
            # Laplace 平滑增长倍数，防止除零夸大为无穷大
            smoothed_base = max(b_rate, 0.8 / max(20, baseline_total_mats or recent_total_mats))
            growth_ratio = round(r_rate / smoothed_base, 2)

            # 若并非新出现概念且归一化频率相比历史基线完全没有上升（常青老话题），剔除！
            if b_mats >= 3 and growth_ratio < 1.25:
                continue

            # 检查是否主要由基线期未出现的新接入订阅源贡献
            new_pub_mentions = sum(1 for x in r_arts if x["pub_key"] not in baseline_pubs)
            new_pub_share = (new_pub_mentions / raw_mentions) if baseline_pubs else 0.0

            # L1/L2 一手比例、机构类型多样性与领域分布
            primary_ratio = primary_mats / distinct_mats
            inst_types = {str(x.get("pub_type") or "机构") for x in r_arts if x.get("pub_type")}
            dom_Counter = Counter(x["primary_domain"] for x in r_arts if x.get("primary_domain"))
            primary_dom = dom_Counter.most_common(1)[0][0] if dom_Counter else "信息技术与人工智能"
            sec_doms = [d for d, _ in dom_Counter.most_common(4) if d != primary_dom]

            # 按独立材料去重挑选代表性支撑文章并逐篇执行 quote_verifier 原文引语核验
            kws = sorted(concept_kws[ckey])
            evidence_items: list[dict] = []
            seen_mats_ev: set[str] = set()
            for x in sorted(
                r_arts,
                key=lambda item: (
                    0 if item["is_primary_material"] else 1,
                    -(len(item.get("clean_body") or "")),
                ),
            ):
                if x["mat_key"] in seen_mats_ev:
                    continue
                seen_mats_ev.add(x["mat_key"])
                vq = _extract_verified_quote(x.get("clean_body"), kws)
                ev_links = art_to_events.get(int(x["article_id"]), [])
                evidence_items.append({
                    "article_id": int(x["article_id"]),
                    "event_id": ev_links[0]["event_id"] if ev_links else None,
                    "pub_id": x.get("pub_id"),
                    "publisher_name": x.get("pub_name"),
                    "source_tier": x.get("source_tier"),
                    "source_identity": x.get("mat_key"),
                    "title": x.get("original_title"),
                    "title_zh": x.get("title_zh"),
                    "published_at": x["pub_dt"],
                    "quote_snippet": vq.get("snippet"),
                    "quote_verified": bool(vq.get("quote_verified")),
                    "char_start": vq.get("char_start"),
                    "char_end": vq.get("char_end"),
                })
                if len(evidence_items) >= 8:
                    break

            verified_quotes = sum(1 for e in evidence_items if e["quote_verified"])
            verified_ratio = verified_quotes / max(1, len(evidence_items))
            if verified_quotes == 0:
                # Gate Guardrail #3：没有任何可核实原文引语的候选不得立项为弱信号
                continue

            dates_sorted = sorted({x["pub_dt"].date() for x in r_arts})
            span_days = (dates_sorted[-1] - dates_sorted[0]).days + 1 if dates_sorted else 1
            combined_sample_text = " ".join(
                (x.get("original_title") or "") + " " + (x.get("clean_body") or "")[:400]
                for x in r_arts[:5]
            )
            has_metrics = bool(_METRIC_OR_REG_RE.search(combined_sample_text))

            score_pack = scoring.compute_scores(
                independent_source_count=ind_sources,
                primary_material_count=primary_mats,
                raw_mention_count=raw_mentions,
                reprint_filtered_count=reprint_filtered,
                primary_ratio=primary_ratio,
                verified_quote_ratio=verified_ratio,
                publisher_entropy=pub_entropy,
                distinct_institution_types=max(1, len(inst_types)),
                distinct_domains_count=max(1, len(dom_Counter)),
                baseline_rate=b_rate,
                recent_rate=r_rate,
                growth_ratio=growth_ratio,
                new_pub_share=new_pub_share,
                span_days=span_days,
                has_structured_claims_or_metrics=has_metrics,
                counter_checked=False,
            )

            # 关联事件、主张、专题与实体 ID
            linked_eids: list[str] = []
            for x in r_arts:
                for ev in art_to_events.get(int(x["article_id"]), []):
                    if ev["event_id"] not in linked_eids:
                        linked_eids.append(ev["event_id"])
            linked_cids: list[int] = []
            r_aid_set = set(aid_list)
            for eid in linked_eids[:6]:
                for cl in event_to_claims.get(eid, []):
                    if not cl["support_article_ids"] or (set(cl["support_article_ids"]) & r_aid_set):
                        if cl["claim_id"] not in linked_cids:
                            linked_cids.append(cl["claim_id"])

            linked_tids: list[int] = []
            blob_low = combined_sample_text.lower()
            for ut in user_topics:
                if any(kw in blob_low for kw in ut["keywords"]):
                    linked_tids.append(ut["id"])

            linked_ent_ids: list[str] = []
            for kw in kws:
                eid_hit = entity_name_to_id.get(kw.lower())
                if eid_hit and eid_hit not in linked_ent_ids:
                    linked_ent_ids.append(eid_hit)

            pub_names = []
            for x in r_arts:
                pn = x.get("pub_name") or x.get("pub_id")
                if pn and pn not in pub_names:
                    pub_names.append(pn)

            meta = concept_meta[ckey]
            title_final = meta["title"]
            if ckey.startswith("concept:") and len(evidence_items) >= 2:
                # 为多源实体概念生成更可读的中文标题
                lead_term = kws[0] if kws else ckey.replace("concept:", "")
                title_final = f"围绕「{lead_term}」的跨机构技术/政策动态升温（{ind_sources} 独立源）"

            what_changed = (
                f"在 {recent_start.strftime('%Y-%m-%d')} 至 {as_of_dt.strftime('%Y-%m-%d')} 窗口内，"
                f"共 {identities['independent_organizations']} 个独立发布机构（{'、'.join(pub_names[:4])}）发布了 {distinct_mats} 份去重材料"
                f"（原始提及 {raw_mentions} 篇，已剔除同源转载 {reprint_filtered} 篇）。"
            )
            why_early = (
                f"历史基线窗口（前 {baseline_days} 天）同口径材料仅 {b_mats} 份，"
                f"经活跃信源体量归一化后出现频率上升至基线的 {growth_ratio:.1f} 倍，尚未演化为大众媒体泛滥通稿。"
            )
            why_imp = meta["why"] or (
                f"涉及 {primary_dom} 领域的多个无转载关联机构（含 {round(primary_ratio * 100)}% 一手材料）"
                "在相近时间窗口独立披露相关技术演进或治理动作。"
            )
            uncertainty = (
                "当前仍属早期多源异动线索：部分机构材料侧重局部场景验证或征求意见阶段，"
                "需结合反向证伪检索排查既有成熟替代方案、落地阻力与统计抽样偏差。"
            )

            state = scoring.decide_lifecycle_state(
                abstained=False,
                independent_source_count=ind_sources,
                verified_quote_count=verified_quotes,
                growth_ratio=growth_ratio,
                score_total=score_pack["score_total"],
                counter_checked=False,
            )

            sig_hash = hashlib.sha1(f"{ckey}|{discovery_mode}".encode("utf-8")).hexdigest()[:16]
            signal_id = f"WS{sig_hash}"

            candidates.append({
                "signal_id": signal_id,
                "concept_key": ckey,
                "title": title_final[:290],
                "summary": f"{what_changed} {why_imp}"[:600],
                "signal_kind": meta["kind"],
                "domain": primary_dom,
                "secondary_domains": sec_doms,
                "state": state,
                "discovery_mode": discovery_mode.upper(),
                "as_of_source": as_of_source,
                "window_start": recent_start,
                "window_end": as_of_dt,
                "what_changed": what_changed,
                "why_early": why_early,
                "why_important": why_imp,
                "uncertainty_note": uncertainty,
                "keywords": kws,
                "raw_mention_count": raw_mentions,
                "deduped_material_count": distinct_mats,
                "independent_organization_count": identities["independent_organizations"],
                "supporting_evidence_count": len(evidence_items),
                "primary_material_count": primary_mats,
                "analysis_material_count": analysis_mats,
                "unknown_role_material_count": unknown_mats,
                "independent_source_count": ind_sources,
                "distinct_institution_types": max(1, len(inst_types)),
                "reprint_filtered_count": reprint_filtered,
                "backfill_filtered_count": telemetry["backfill_recent_filtered"],
                "active_search_filtered_count": telemetry["active_search_filtered"],
                "publisher_entropy": pub_entropy,
                "baseline_rate": round(b_rate, 6),
                "recent_rate": round(r_rate, 6),
                "growth_ratio": growth_ratio,
                "debiasing_check": {
                    "passed": True,
                    "min_independent_sources": min_independent_sources,
                    "actual_independent_sources": ind_sources,
                    "publisher_entropy": pub_entropy,
                    "primary_ratio": round(primary_ratio, 3),
                    "new_publisher_share": round(new_pub_share, 3),
                    "reasons": [
                        f"二分图独立信源 {ind_sources} 个 ≥ 门槛 {min_independent_sources}",
                        f"发布机构香农熵 {pub_entropy:.2f} ≥ 0.45（非单机构连发）",
                        f"原文逐字核实引语 {verified_quotes}/{len(evidence_items)} 篇",
                        "已严格排除 BACKFILL 历史补采、UNKNOWN_DATE 无日期页与 EVENT_SEARCH 主动搜索回声",
                    ],
                },
                "linked_event_ids": linked_eids[:12],
                "linked_article_ids": [e["article_id"] for e in evidence_items],
                "linked_topic_ids": linked_tids[:8],
                "linked_entity_ids": linked_ent_ids[:12],
                "linked_claim_ids": linked_cids[:12],
                "evidence_items": evidence_items,
                **score_pack,
            })

        # 去重高度重叠的文章集合（若某泛化 concept:* 与 probe:* 文章重合度 >= 70%，保留得分更高者）
        candidates.sort(key=lambda c: (-c["score_total"], -c["independent_source_count"]))
        deduped: list[dict] = []
        for cand in candidates:
            aset = set(cand["linked_article_ids"])
            overlap_dup = False
            for kept in deduped:
                kset = set(kept["linked_article_ids"])
                if aset and kset and len(aset & kset) / min(len(aset), len(kset)) >= 0.70:
                    overlap_dup = True
                    break
            if not overlap_dup:
                deduped.append(cand)
            if len(deduped) >= limit:
                break

        return {
            "ok": True,
            "abstained": len(deduped) == 0,
            "abstain_reason": (
                "当前时间窗口内所有候选均未同时通过「跨机构独立信源 ≥ 2」与「相对历史基线增长」双重去偏置检验，系统诚实返回 0 条弱信号。"
                if len(deduped) == 0
                else None
            ),
            "candidates": deduped,
            "suppressed_examples": suppressed_examples,
            "telemetry": telemetry,
            "data_staleness": data_staleness,
        }
    finally:
        con.close()


def naive_keyword_baseline(
    *,
    as_of: datetime,
    recent_days: int = 7,
    baseline_days: int = 28,
    top_n: int = 10,
) -> list[dict]:
    """朴素词频/标签暴涨基线（不做 source_identity 去重、不做单机构熵抑制、不过滤泛词），用于 §13 回放对比评测。"""
    con = raw_connect()
    try:
        as_of_dt = _parse_dt(as_of) or datetime.now(timezone.utc).replace(tzinfo=None)
        recent_start = as_of_dt - timedelta(days=recent_days)
        baseline_start = recent_start - timedelta(days=baseline_days)

        rows = con.execute("""
            SELECT article_id, pub_id, original_title, topic_tags, published_at
            FROM articles
            WHERE published_at IS NOT NULL AND published_at <= ?
        """, (as_of_dt.isoformat(sep=" "),)).fetchall()

        r_cnt: Counter = Counter()
        b_cnt: Counter = Counter()
        r_pubs: dict[str, set[str]] = defaultdict(set)

        for aid, pub_id, title, ttags, pub_at in rows:
            dt = _parse_dt(pub_at)
            if dt is None or dt <= baseline_start:
                continue
            toks = set()
            for t in (ttags or "").split(","):
                if len(t.strip()) >= 3:
                    toks.add(t.strip().lower())
            for w in re.findall(r"[A-Za-z][A-Za-z0-9.\-]{3,}|[\u4e00-\u9fff]{2,6}", title or ""):
                toks.add(w.lower())
            is_rec = dt > recent_start
            for tk in toks:
                if is_rec:
                    r_cnt[tk] += 1
                    r_pubs[tk].add(pub_id or f"A:{aid}")
                else:
                    b_cnt[tk] += 1

        ranked = []
        for tk, rc in r_cnt.items():
            if rc < 4:
                continue
            bc = b_cnt.get(tk, 0)
            ratio = rc / max(1.0, bc / 4.0)
            ranked.append({
                "term": tk,
                "recent_raw_count": rc,
                "baseline_raw_count": bc,
                "distinct_publishers": len(r_pubs[tk]),
                "is_single_source_noise": len(r_pubs[tk]) <= 1,
                "is_generic_umbrella": tk in GENERIC_CONCEPT_STOPWORDS,
                "raw_spike_ratio": round(ratio, 2),
            })
        ranked.sort(key=lambda x: (-x["raw_spike_ratio"], -x["recent_raw_count"]))
        return ranked[:top_n]
    finally:
        con.close()
