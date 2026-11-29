"""
events/core.py —— 事件基础：类型体系、时间精度、事件键、从文章生成事件种子

设计要点（任务书 §07/§10/§13）：
  · 事件类型决定"时间窗口"与"是否允许合并"——不同事件类型的时长差异极大。
  · 事件发生时间允许未知/区间，绝不编造精确日期。
  · 事件种子优先**复用已有 L2 分析结果**（中文标题、摘要、关键事实、主题词、内容类型），
    避免为同一篇文章重复付费。
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta

CLUSTER_VERSION = "2026-11-29.v05"   # v0.5：多通道召回 + 正文Shingle + 战役/事故锚点 + 官方版本系列 + 7类关系边界

# ---------------------------------------------------------------- 事件类型
EVENT_TYPES = {
    "PRODUCT_RELEASE": "产品/技术发布",
    "POLICY": "政策/监管变化",
    "ECON_DATA": "经济数据发布",
    "RESEARCH": "科研成果",
    "BUSINESS_DEAL": "投融资/并购/合作",
    "FINANCE_RESULTS": "财报与业绩",
    "INFRASTRUCTURE": "产能/基建/工程",
    "LEGAL": "诉讼/判决/执法",
    "PERSONNEL": "人事变动",
    "STANDARD": "标准与规范",
    "INCIDENT": "事故/安全事件",
    "OTHER": "其他",
}

# 每类事件允许的"同一事件"时间跨度（天）—— 政策/科研远长于产品发布
TIME_WINDOW_DAYS = {
    "PRODUCT_RELEASE": 45,
    "POLICY": 400,
    "ECON_DATA": 120,
    "RESEARCH": 900,
    "BUSINESS_DEAL": 180,
    "FINANCE_RESULTS": 120,
    "INFRASTRUCTURE": 730,
    "LEGAL": 540,
    "PERSONNEL": 90,
    "STANDARD": 540,
    "INCIDENT": 120,
    "OTHER": 180,
}

TIME_PRECISIONS = ("EXACT", "DATE", "MONTH", "RANGE", "UNKNOWN")

# ---------------------------------------------------------------- 内容类型 → 事件类型
KIND_TO_EVENT_TYPE = {
    "TECH_RELEASE": "PRODUCT_RELEASE",
    "POLICY": "POLICY",
    "ECON_DATA": "ECON_DATA",
    "SCIENCE": "RESEARCH",
    "PAPER": "RESEARCH",
    "DATASET": "RESEARCH",
    "BUSINESS": "BUSINESS_DEAL",
    "MAJOR_EVENT": "OTHER",
    "ROUTINE": "OTHER",
}

# 不适合作独立事件的内容类型（仍保留文章，只是不进事件中心）
NON_EVENT_KINDS = {"MARKETING", "EVENT_PROMO"}

# 强特征（优先于泛化动词）：政策法规、标准规范、事故安全
# 说明：只用"强"词。bare 的 standard / specification / protocol / storage 之类
# 在技术文章里到处都是，会把 "Kubernetes v1.37: Hardening Container Storage" 误判成 STANDARD。
_STRONG_RULES = [
    ("LEGAL", r"(判决|裁定|起诉|诉讼|罚款|处罚|反垄断|合规调查|"
              r"\b(?:ruling|lawsuit|indictment|settlement with)\b)"),
    ("STANDARD", r"(国家标准|行业标准|技术规范|"
                 r"\b(?:ISO|IEC|IEEE|ITU|RFC|GB/T)\s?\d+[\w.\-]*|"
                 r"\bstandards? (?:body|organisation|organization|release)\b)"),
    ("POLICY", r"(政策|法规|条例|办法|规定|细则|新规|监管|征求意见|生效|"
                r"\b(?:executive order|tariff|sanction|consultation paper|"
                r"bill (?:passes|passed)|royal assent)\b)"),
    ("INCIDENT", r"(事故|故障|泄漏|爆炸|停产|召回|"
                 r"\b(?:outage|data breach|explosion|recall of)\b)"),
]

_TITLE_VERB_RULES = [
    # v0.4.1 修复：原先裸 `guidance` 会把 GOV.UK/MoD 的 Guidance 类页面（统计说明、道路安全说明、
    # 国防新闻标题里的 "operational guidance"）全判成"财报与业绩"，实测 7 篇 FINANCE_RESULTS 里
    # 6 篇是误判（238/240/248/252/617/844）。改成只在"财务语境"下才算 guidedance。
    ("FINANCE_RESULTS", r"(财报|业绩|营收|净利润|earnings|revenue|quarterly results|"
                        r"(?:full[- ]year|fiscal[- ]year|earnings|revenue|profit|financial|"
                        r"quarterly)[^,，。;]{0,40}guidance|"
                        r"guidance[^,，。;]{0,30}(?:earnings|revenue|profit|fiscal|"
                        r"full[- ]year|quarterly))"),
    ("BUSINESS_DEAL", r"(收购|并购|融资|投资|合作|合资|acquisition|merger|funding|invests|"
                       r"partnership|joint venture)"),
    ("PRODUCT_RELEASE", r"(发布|推出|上线|开源|generally available|launch|unveil|introduc|"
                         r"release[sd]?|ships|now available)"),
    ("POLICY", r"(政策|法规|条例|新规|监管|征求意见|生效|policy|regulation|directive|rule|"
                r"executive order|tariff|sanction|consultation)"),
    ("ECON_DATA", r"(统计|数据|指数|利率|通胀|gdp|cpi|pmi|survey|statistics|index|rate decision)"),
    ("RESEARCH", r"(研究|论文|发现|试验|study|research|trial|paper|preprint|finding)"),
    ("INFRASTRUCTURE", r"(工厂|产线|基地|开工|投产|建设|plant|factory|fab|capacity|"
                        r"infrastructure|construction)"),
    ("LEGAL", r"(判决|裁定|起诉|诉讼|罚款|处罚|court|ruling|lawsuit|fine|penalty|charged)"),
    ("PERSONNEL", r"(任命|辞职|卸任|appoint|resign|steps down|named as)"),
    ("STANDARD", r"(标准|规范|standard|specification|protocol)"),
    ("INCIDENT", r"(事故|故障|泄漏|爆炸|outage|breach|incident|explosion)"),
]


def guess_event_type(*, content_kind: str | None, title: str | None,
                     body: str | None = None) -> tuple[str, str]:
    """(event_type, reason) —— 规则优先，标题命中优先于正文"""
    t = (title or "").lower()
    for etype, pat in _STRONG_RULES:
        if re.search(pat, t, re.I):
            return etype, "标题命中强特征 %s" % EVENT_TYPES[etype]
    for etype, pat in _TITLE_VERB_RULES:
        if re.search(pat, t, re.I):
            return etype, "标题命中 %s 特征" % EVENT_TYPES[etype]
    base = KIND_TO_EVENT_TYPE.get((content_kind or "").upper())
    if base and base != "OTHER":
        return base, "内容类型 %s → %s" % (content_kind, EVENT_TYPES[base])
    b = (body or "")[:1500].lower()
    for etype, pat in _TITLE_VERB_RULES:
        if re.search(pat, b, re.I):
            return etype, "正文命中 %s 特征" % EVENT_TYPES[etype]
    return "OTHER", "无明确事件类型特征"


# ---------------------------------------------------------------- 时间
_MONTHS_EN = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"], start=1)}

_DATE_YMD = re.compile(r"(20\d{2})\s*[-/年]\s*(\d{1,2})\s*[-/月]\s*(\d{1,2})")
_DATE_YM = re.compile(r"(20\d{2})\s*[-/年]\s*(\d{1,2})\s*(?:月|(?=\s|$))")
_DATE_EN = re.compile(r"(\d{1,2})\s+(january|february|march|april|may|june|july|august|"
                      r"september|october|november|december)\s+(20\d{2})", re.I)
_DATE_END = re.compile(r"(202\d|203\d)\s*年?\s*(?:底|末|下半年|上半年|内|前)?")


def parse_occurred(text: str) -> tuple[datetime | None, datetime | None, str]:
    """从文本里解析事件发生时间 → (start, end, precision)

    绝不猜：解析不到就返回 (None, None, 'UNKNOWN')。
    """
    t = text or ""
    m = _DATE_YMD.search(t)
    if m:
        try:
            d = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            return d, d, "DATE"
        except ValueError:
            pass
    m = _DATE_EN.search(t)
    if m:
        try:
            d = datetime(int(m.group(3)), _MONTHS_EN[m.group(2).lower()], int(m.group(1)))
            return d, d, "DATE"
        except ValueError:
            pass
    m = _DATE_YM.search(t)
    if m:
        try:
            y, mo = int(m.group(1)), int(m.group(2))
            start = datetime(y, mo, 1)
            end = datetime(y + (mo // 12), (mo % 12) + 1, 1) - timedelta(days=1)
            return start, end, "MONTH"
        except ValueError:
            pass
    return None, None, "UNKNOWN"


def norm_text(s: str | None) -> str:
    """规范化：小写、去标点、压缩空白、全角转半角"""
    t = unicodedata.normalize("NFKC", s or "").lower()
    t = re.sub(r"[\s\u3000]+", " ", t)
    t = re.sub(r"[^\w\u4e00-\u9fff]+", " ", t)
    return t.strip()


_STOP = set("""
a an the of for to in on at by with from and or is are was were be been being this that these
those it its as into over under after before than then so such not no nor but if while about
new news update updates report reports announce announces announced announce: said says
""".split())


def tokens(s: str | None) -> set[str]:
    """英文按词、中文按 2-gram，供召回与相似度使用"""
    t = norm_text(s)
    if not t:
        return set()
    out: set[str] = set()
    for w in re.findall(r"[a-z0-9][a-z0-9\-.]{1,}", t):
        if w in _STOP or len(w) < 2:
            continue
        out.add(w)
    for run in re.findall(r"[\u4e00-\u9fff]{2,}", t):
        for i in range(len(run) - 1):
            out.add(run[i:i + 2])
    return out


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def overlap_ratio(a: set[str], b: set[str]) -> float:
    """相对较小集合的覆盖率（用于"关键实体是否被包含"）"""
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


# ---------------------------------------------------------------- 实体抽取（轻量、规则）
_ORG_SUFFIX = re.compile(
    r"\b([A-Z][A-Za-z0-9&.\-]{1,}(?:\s+[A-Z][A-Za-z0-9&.\-]{1,}){0,4}\s+"
    r"(?:Inc|Corp|Corporation|Ltd|Limited|Group|Holdings|Company|Bank|Agency|Ministry|"
    r"Commission|Council|University|Institute|Foundation|Association|Authority|Committee))\b")
_ORG_CN = re.compile(r"([\u4e00-\u9fff]{2,12}(?:部|委|局|厅|院|所|集团|公司|银行|大学|协会|"
                     r"委员会|管理局|交易所|实验室|基金会))")
_PRODUCT_HINT = re.compile(r"\b([A-Z][A-Za-z]*[\s\-]?\d+(?:\.\d+)?(?:\s?(?:Pro|Max|Mini|Plus|"
                           r"Turbo|Ultra|Lite))?)\b")


def extract_entities(title: str | None, body: str | None = None,
                     publisher: str | None = None) -> dict:
    """返回 {"organizations": [...], "products": [...], "regulation": [...], "locations": [...]}"""
    text = (title or "") + "\n" + (body or "")[:4000]
    orgs: list[str] = []
    if publisher:
        orgs.append(publisher.strip())
    for m in _ORG_SUFFIX.finditer(text):
        orgs.append(m.group(1).strip())
    for m in _ORG_CN.finditer(text):
        orgs.append(m.group(1).strip())
    products = [m.group(1).strip() for m in _PRODUCT_HINT.finditer(text)]
    regs = [m.group(1).strip() for m in re.finditer(
        r"\b([A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+){0,3}\s+(?:Act|Regulation|Directive|Rule|Bill))\b",
        text)]
    # 去重、限长
    def _dedupe(xs: list[str], n: int = 8) -> list[str]:
        seen, out = set(), []
        for x in xs:
            k = norm_text(x)
            if not k or k in seen or len(k) < 3:
                continue
            seen.add(k)
            out.append(x[:80])
        return out[:n]
    return {"organizations": _dedupe(orgs), "products": _dedupe(products),
            "regulations": _dedupe(regs)}


def entity_key(etype: str, orgs: list[str], products: list[str], topic_key: str | None) -> str:
    """事件"身份键"：类型 + 主体（机构/产品）。用于快速判定是否可能同一事件，不是唯一标识。"""
    base = "|".join([etype, (orgs[0] if orgs else ""), (products[0] if products else ""),
                     topic_key or ""])
    return hashlib.sha1(base.encode("utf-8")).hexdigest()[:24]


def make_event_id(seed: str) -> str:
    return "EV" + hashlib.sha1(("%s|%s" % (seed, CLUSTER_VERSION)).encode("utf-8")
                               ).hexdigest()[:18]


# ---------------------------------------------------------------- 事件种子
_REPO_BOILERPLATE_RE = re.compile(
    r"published\s+[a-z]+\s+\d{1,2},?\s+\d{4}\s*\|\s*version\s+v?\d+[\w.\-]*",
    re.I,
)
_OPERATION_RE = re.compile(
    r"\b(exercise\s+[a-z0-9][\w\-]*(?:\s+[a-z0-9][\w\-]*){0,3}"
    r"|operation\s+[a-z0-9][\w\-]*(?:\s+[a-z0-9][\w\-]*){0,2}"
    r"|joint\s+pacific\s+multinational\s+readiness\s+center\s+rotation\s+\d{2}[-/]\d{2}"
    r"|jpmrc\s*(?:rotation\s*)?\d{2}[-/]\d{2}"
    r"|rotation\s+\d{2}[-/]\d{2})\b",
    re.I,
)
_CVE_NOTICE_RE = re.compile(
    r"\b(cve-\d{4}-\d{4,7}|maritime\s+port\s+authority[^\n]{0,30}?no\.\s*\d+|\bno\.\s*\d{2,4}\s+of\s+20\d{2})\b",
    re.I,
)
# 驼峰式罕见技术/机构专名（如 eMudhra, Java4Shell, ruby2shell, phpAfterShell, AlphaFold, SuperPOD）
_CAMEL_ID_RE = re.compile(
    r"\b([a-z]+[A-Z][A-Za-z0-9]{2,}|[A-Z][a-z]+[0-9]+[A-Z][A-Za-z0-9]*|[A-Z][a-z]{2,}[A-Z][A-Za-z0-9]{2,})\b"
)
_CAMEL_STOP = {
    "github", "gitlab", "youtube", "linkedin", "javascript", "typescript", "postgresql",
    "wordpress", "powerpoint", "sharepoint", "macbook", "iphone", "ipad", "chatgpt",
    "openai", "deepmind", "biorxiv", "medrxiv", "datacite", "prnewswire", "businesswire",
    "globenewswire", "cloudwatch", "cloudflare", "cybersecurity", "mastercard", "eurostat",
}
_RELEASE_SERIES_COLON_RE = re.compile(
    r"^\s*([A-Za-z][A-Za-z0-9_.\-]{1,28})\s+v?(\d+\.\d+)\s*:\s*(.+)$"
)
_PRERELEASE_HINT_RE = re.compile(
    r"\b(sneak\s+peek|preview|what\s+to\s+expect|upcoming|call\s+for\s+proposals|"
    r"rc\d+|beta\.\d+|alpha\.\d+)\b",
    re.I,
)


def compute_body_shingles(body: str | None, max_chars: int = 1400, limit: int = 140) -> set[str]:
    """提取正文前段 5-词 / 6-字归一化特征指纹，用于跨机构联合通稿（如 BoE+FCA）与同源数据集切分识别。"""
    if not body:
        return set()
    cleaned = _REPO_BOILERPLATE_RE.sub(" ", body[:max_chars])
    # 去掉 Markdown 标题井号与多余空白
    cleaned = re.sub(r"[#*`_>|]+", " ", cleaned)
    nt = norm_text(cleaned)
    if len(nt) < 40:
        return set()
    words = [w for w in nt.split() if len(w) >= 2]
    out: set[str] = set()
    if len(words) >= 6:
        for i in range(min(len(words) - 4, limit)):
            gram = " ".join(words[i:i + 5])
            out.add(hashlib.sha1(gram.encode("utf-8")).hexdigest()[:10])
    cjk_runs = "".join(re.findall(r"[\u4e00-\u9fff]+", nt))
    if len(cjk_runs) >= 12:
        for i in range(0, min(len(cjk_runs) - 5, limit), 2):
            gram = cjk_runs[i:i + 6]
            out.add(hashlib.sha1(gram.encode("utf-8")).hexdigest()[:10])
    return out


def extract_named_anchors(title: str | None, body: str | None) -> dict:
    """提取高区分度命名行动/演习代号、CVE/通告编号、罕见专名及官方版本系列键。"""
    t_str = (title or "").strip()
    head = t_str + "\n" + (body or "")[:1500]
    ops: set[str] = set()
    for m in _OPERATION_RE.finditer(head):
        raw_op = " ".join(m.group(1).lower().split())
        if "rotation" in raw_op and ("27-01" in raw_op or "jpmrc" in raw_op or "joint pacific" in raw_op):
            m_rot = re.search(r"(\d{2}[-/]\d{2})", raw_op)
            if m_rot:
                ops.add("jpmrc_rotation_" + m_rot.group(1).replace("/", "-"))
                continue
        ops.add(raw_op)

    cves: set[str] = set()
    for m in _CVE_NOTICE_RE.finditer(t_str + "\n" + (body or "")[:600]):
        cves.add(" ".join(m.group(1).lower().split()))

    rare_ids: set[str] = set()
    for m in _CAMEL_ID_RE.finditer(t_str + " " + (body or "")[:500]):
        tok = m.group(1)
        tl = tok.lower()
        if tl not in _CAMEL_STOP and len(tl) >= 5:
            rare_ids.add(tl)

    series_key: str | None = None
    is_prerelease = bool(_PRERELEASE_HINT_RE.search(t_str))
    if not is_prerelease:
        m_ser = _RELEASE_SERIES_COLON_RE.match(t_str)
        if m_ser:
            prod = m_ser.group(1).lower()
            ver = m_ser.group(2).lower()
            series_key = f"{prod}:{ver}"

    return {
        "operations": sorted(ops),
        "cves": sorted(cves),
        "rare_ids": sorted(rare_ids),
        "series_key": series_key,
        "is_prerelease": is_prerelease,
    }


@dataclass
class EventSeed:
    """从一篇文章推导出的事件种子（优先复用 L2 结果，零额外 AI 成本）"""
    article_id: int
    event_type: str
    type_reason: str
    title_zh: str
    title_original: str
    summary: str
    domain: str | None
    entities: dict = field(default_factory=dict)
    occurred_at: datetime | None = None
    occurred_end_at: datetime | None = None
    occurred_precision: str = "UNKNOWN"
    published_at: datetime | None = None
    facts: list[str] = field(default_factory=list)
    numbers: list[str] = field(default_factory=list)
    topic_tags: list[str] = field(default_factory=list)
    publisher: str | None = None
    source_tier: str | None = None
    value_tier: str | None = None
    global_importance: float | None = None
    time_state: str | None = None
    is_backfill: bool = False
    token_set: set[str] = field(default_factory=set)
    entity_key: str = ""
    source_identity: str | None = None
    source_identity_kind: str | None = None
    content_kind: str | None = None
    body_shingles: set[str] = field(default_factory=set)
    named_anchors: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        d = dict(self.__dict__)
        d["token_set"] = sorted(self.token_set)[:80]
        d["body_shingles"] = sorted(self.body_shingles)[:40]
        for k in ("occurred_at", "occurred_end_at", "published_at"):
            d[k] = d[k].isoformat() if d[k] else None
        return d


def build_seed(*, article_id: int, title: str | None, title_zh: str | None,
               summary_zh: str | None, body: str | None, content_kind: str | None,
               primary_domain: str | None, publisher: str | None, source_tier: str | None,
               value_tier: str | None, global_importance: float | None,
               published_at: datetime | None, time_state: str | None,
               topic_tags: list[str] | None, key_facts: list[str] | None,
               rule_tier: str | None = None,
               source_identity: str | None = None,
               source_identity_kind: str | None = None) -> EventSeed:
    etype, reason = guess_event_type(content_kind=content_kind, title=title or title_zh,
                                     body=body)
    occ_start, occ_end, precision = parse_occurred((title or "") + " " + (summary_zh or ""))
    if occ_start is None and published_at is not None:
        precision = "UNKNOWN"
    feed_like = (content_kind or "").upper() in ("PAPER", "DATASET")
    ents = extract_entities(title or title_zh, body, None if feed_like else publisher)
    anchors = extract_named_anchors(title or title_zh, body)
    nums = re.findall(r"\d+(?:[.,]\d+)?\s*(?:%|亿|万亿|million|billion|trillion)?",
                      " ".join(key_facts or []) + " " + (summary_zh or ""))[:8]
    tags = topic_tags or []
    shingles = compute_body_shingles(body)
    tok_src = " ".join([
        title_zh or "", title or "", summary_zh or "",
        " ".join(tags), " ".join(anchors.get("operations") or []),
        " ".join(anchors.get("rare_ids") or []),
    ])
    seed = EventSeed(
        article_id=article_id, event_type=etype, type_reason=reason,
        title_zh=(title_zh or title or "")[:300],
        title_original=(title or "")[:400],
        summary=(summary_zh or (key_facts[0] if key_facts else "") or (title or ""))[:800],
        domain=primary_domain,
        entities=ents,
        occurred_at=occ_start, occurred_end_at=occ_end, occurred_precision=precision,
        published_at=published_at, facts=list(key_facts or [])[:6], numbers=nums,
        topic_tags=tags[:6], publisher=publisher, source_tier=source_tier,
        value_tier=value_tier or rule_tier, global_importance=global_importance,
        time_state=time_state, is_backfill=(time_state == "BACKFILL"),
        token_set=tokens(tok_src),
        source_identity=source_identity,
        source_identity_kind=source_identity_kind,
        content_kind=content_kind,
        body_shingles=shingles,
        named_anchors=anchors,
    )
    seed.entity_key = entity_key(etype, ents["organizations"], ents["products"],
                                 (tags[0] if tags else None))
    return seed
