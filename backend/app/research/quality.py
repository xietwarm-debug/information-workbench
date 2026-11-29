"""
research/quality.py —— 搜索结果质量筛选与权威信源加权（Stage B 升级版）

搜索排名 ≠ 信息质量。这里对每条结果做**可解释打分**（规则为主，结合 Phase 1 权威机构域名库），
并给出 ACCEPT / REJECT / SKIP 三态处置与理由：
  · 内容农场 / SEO 聚合页 / 营销页 / 社交碎片 → 拒绝
  · 同域名已在事件证据里 → 降权（不算新增来源）
  · 官方域名（政府/国际组织/大学/期刊/arXiv/DOI + Phase 1 已入库权威机构域名）→ 提权
  · 标题/摘要/URL 与查询无实质交集 → 拒绝（防止无关结果混入）
"""
from __future__ import annotations

import re
import threading
import unicodedata
from urllib.parse import urlparse

# 一手/官方域名后缀
OFFICIAL_TLD = (
    ".gov", ".gov.uk", ".gov.cn", ".europa.eu", ".int", ".mil", ".edu", ".ac.uk",
    ".gouv.fr", ".bund.de", ".go.jp", ".go.kr", ".gob.es", ".admin.ch", ".gc.ca",
    ".gov.au", ".gov.sg", ".org.cn", ".ac.cn", ".edu.cn", ".ac.jp",
)

# 常见国际组织、央行、监管、标准组织、顶级学术仓储与开源基础设施官方域名
OFFICIAL_HOSTS = (
    "europa.eu", "eur-lex.europa.eu", "artificialintelligenceact.eu",
    "un.org", "worldbank.org", "imf.org", "oecd.org", "bis.org",
    "who.int", "wto.org", "iea.org", "federalreserve.gov", "ecb.europa.eu",
    "bankofengland.co.uk", "fca.org.uk", "bundesnetzagentur.de", "smard.de",
    "cnil.fr", "data.gouv.fr", "meti.go.jp", "jetro.go.jp",
    "pbc.gov.cn", "stats.gov.cn", "cas.cn", "caam.org.cn",
    "arxiv.org", "doi.org", "openalex.org", "nature.com", "science.org",
    "sciencedirect.com", "springer.com", "wiley.com", "biorxiv.org", "medrxiv.org",
    "zenodo.org", "aclanthology.org", "ebi.ac.uk", "acm.org", "ieee.org",
    "nih.gov", "cdc.gov", "bls.gov", "bea.gov", "ustr.gov", "cisa.gov",
    "gov.uk", "ons.gov.uk", "sec.gov", "nist.gov", "iso.org", "w3.org", "ietf.org",
    "kubernetes.io", "postgresql.org", "rust-lang.org", "python.org", "peps.python.org",
    "mozilla.org", "linuxfoundation.org", "cncf.io", "apache.org",
    "github.com", "huggingface.co",
    "nvidia.com", "cloudflare.com", "tsmc.com", "openai.com", "anthropic.com",
)

# 低质特征（注意：绝不把 .pdf 列为低质特征！PDF 往往是一手公报/论文原文）
FARM_PATTERNS = re.compile(
    r"(/tag/|/category/|/author/|/page/\d|/search\?|/login|/signup|/subscribe|"
    r"utm_|/amp$|/feed$)",
    re.I,
)
SPAM_HOSTS = (
    "pinterest.", "facebook.", "twitter.", "x.com", "instagram.", "linkedin.com/company",
    "youtube.", "reddit.", "quora.", "medium.com/@", "tiktok.", "csdn.net", "baijiahao.",
    "sohu.com/a/", "163.com/dy/", "toutiao.com",
)
LOW_VALUE_WORDS = (
    "press release distribution", "sponsored", "advertorial", "coupon",
    "best deals", "top 10 ", "how to make money", "buy cheap",
)

_QUERY_META_STOP = {
    "official", "text", "announcement", "press", "release", "paper", "arxiv",
    "doi", "report", "statistics", "documentation", "update", "follow-up",
    "followup", "latest", "news", "the", "and", "for", "with", "from", "into",
    "官方", "原文", "公告", "论文", "报告", "统计", "数据", "最新", "进展", "政策", "文档",
}

_PHASE1_LOCK = threading.Lock()
_PHASE1_DOMAINS: set[str] | None = None


def _phase1_domains() -> set[str]:
    """懒加载 Phase 1 已验证的 1,171 家机构官方域名，联通权威信源库与主动搜索评分。"""
    global _PHASE1_DOMAINS
    if _PHASE1_DOMAINS is not None:
        return _PHASE1_DOMAINS
    with _PHASE1_LOCK:
        if _PHASE1_DOMAINS is not None:
            return _PHASE1_DOMAINS
        doms: set[str] = set()
        try:
            from ..db import raw_connect
            con = raw_connect()
            try:
                rows = con.execute(
                    "SELECT homepage FROM publisher "
                    "WHERE tier_top = 'L1' AND homepage IS NOT NULL AND homepage <> ''"
                ).fetchall()
                for (hp,) in rows:
                    d = domain_of(str(hp))
                    if d and "." in d and d not in ("github.io", "blogspot.com", "wordpress.com"):
                        doms.add(d)
            finally:
                con.close()
        except Exception:  # noqa: BLE001
            doms = set()
        _PHASE1_DOMAINS = doms
        return _PHASE1_DOMAINS


def domain_of(url: str) -> str:
    try:
        h = (urlparse(url).hostname or "").lower().strip(".")
        return h[4:] if h.startswith("www.") else h
    except Exception:  # noqa: BLE001
        return ""


def is_official(domain: str) -> bool:
    if not domain:
        return False
    d = domain.lower().strip(".")
    if d.startswith("www."):
        d = d[4:]
    if any(d.endswith(t) for t in OFFICIAL_TLD):
        return True
    if any(d == h or d.endswith("." + h) for h in OFFICIAL_HOSTS):
        return True
    p1 = _phase1_domains()
    if p1 and (d in p1 or any(d.endswith("." + base) for base in p1 if len(base) >= 6)):
        return True
    return False


def _norm(s: str | None) -> str:
    return unicodedata.normalize("NFKC", s or "").lower()


def _token_in_hay(nl: str, hay_n: str) -> bool:
    """拉丁/数字词严格使用词边界匹配（防止 'ai'/'eu'/'act' 命中 'trainium'/'lineup'/'interactive'），中日韩用子串。"""
    if re.fullmatch(r"[a-z0-9\u00c0-\u024f.\-]+", nl):
        pat = r"(?<![a-z0-9\u00c0-\u024f])" + re.escape(nl) + r"(?![a-z0-9\u00c0-\u024f])"
        return bool(re.search(pat, hay_n))
    return nl in hay_n


def _overlap(needles: list[str], hay: str) -> float:
    hay_n = _norm(hay)
    if not needles or not hay_n:
        return 0.0
    # 区分核心线索词与泛化格式词（如 official/paper/arxiv），避免因查询带 "arxiv" 而拉低真实论文官网得分
    core = [n for n in needles if n and _norm(n) not in _QUERY_META_STOP]
    target = core if len(core) >= 2 else [n for n in needles if n]
    if not target:
        return 0.0
    hits = 0.0
    for n in target:
        nl = _norm(n)
        if not nl:
            continue
        if _token_in_hay(nl, hay_n):
            hits += 1.0
        elif len(nl) >= 4 and re.fullmatch(r"[\u4e00-\u9fff]+", nl):
            # 中文长词允许 2-gram 局部命中折算（例如 "新能源汽车" 命中 "新能源乘用车"）
            bgs = [nl[i:i + 2] for i in range(len(nl) - 1)]
            sub = sum(1 for bg in bgs if bg in hay_n) / max(1, len(bgs))
            if sub >= 0.5:
                hits += 0.75 * sub
    return min(1.0, hits / max(1, len(target)))


def score_result(*, title: str | None, url: str, snippet: str | None,
                 needles: list[str], known_domains: set[str] | None = None,
                 published_at: str | None = None, date_from: str | None = None,
                 recency_days: int | None = None) -> dict:
    """返回 {score, decision, reasons, is_primary, domain}"""
    domain = domain_of(url)
    reasons: list[str] = []
    score = 0.45

    if not url or not url.startswith("http"):
        return {"score": 0.0, "decision": "REJECT", "reasons": ["非法 URL"],
                "is_primary": False, "domain": domain}

    if any(s in url.lower() for s in SPAM_HOSTS):
        return {"score": 0.0, "decision": "REJECT", "reasons": ["社交/内容农场聚合平台，非原始来源"],
                "is_primary": False, "domain": domain}

    official = is_official(domain)
    if FARM_PATTERNS.search(url) and not official:
        score -= 0.15
        reasons.append("疑似栏目/搜索/追踪参数页")

    low = _norm(title) + " " + _norm(snippet)
    if any(w in low for w in LOW_VALUE_WORDS):
        score -= 0.25
        reasons.append("营销/低价值内容特征")

    ov_title = _overlap(needles, (title or "") + " " + (snippet or ""))
    ov_url = _overlap(needles, url.replace("-", " ").replace("_", " ").replace("/", " "))
    rel = max(ov_title, ov_url * 0.85)
    score += 0.36 * rel
    if rel <= 0.0:
        reasons.append("与目标查询无词面交集")
        score -= 0.25
    elif rel >= 0.34:
        reasons.append("与目标查询相关（重合度 %.2f）" % rel)

    # 硬性相关性下限：官方域名也不能把"与查询毫无关系"的页面救回来
    if rel < 0.14:
        return {"score": round(max(0.0, min(1.0, score - 0.3)), 3), "decision": "REJECT",
                "reasons": reasons + ["相关性低于下限（%.2f<0.14），拒绝采用" % rel],
                "is_primary": False, "domain": domain}

    if official:
        score += 0.22 if rel >= 0.22 else 0.08
        reasons.append("官方/学术/权威机构域名")
    if domain and known_domains and domain in known_domains:
        score -= 0.12
        reasons.append("该域名已有材料（可能为同站重复报道）")

    is_primary = bool(official and rel >= 0.20)
    if re.search(r"\.(pdf)$", urlparse(url).path or "", re.I):
        score += 0.12
        reasons.append("直接是原始文件（PDF）")
        is_primary = is_primary or rel >= 0.22

    if recency_days and published_at:
        try:
            from datetime import datetime, timezone
            d0 = datetime.fromisoformat(str(published_at)[:10])
            if (datetime.now(timezone.utc).replace(tzinfo=None) - d0).days > recency_days:
                score -= 0.08
                reasons.append("内容较旧")
        except Exception:  # noqa: BLE001
            pass

    score = max(0.0, min(1.0, score))
    if score >= 0.45 and rel >= 0.20:
        decision = "ACCEPT"
    elif score >= 0.30:
        decision = "SKIP"
    else:
        decision = "REJECT"
    if decision == "ACCEPT" and rel < 0.20:
        decision = "SKIP"
        reasons.append("相关性不足 0.20，降为跳过")
    return {"score": round(score, 3), "decision": decision, "reasons": reasons,
            "is_primary": is_primary, "domain": domain, "relevance": round(rel, 3)}


def query_tokens(q: str) -> list[str]:
    """多语种线索词提取（支持英文/拉丁扩展如德法西语、中文词与二元组、日文假名汉字、数字代号）。"""
    qn = unicodedata.normalize("NFKC", q or "")
    out: list[str] = []
    # 拉丁词与数字代号（含德语 äöüß、法语 éèê、版本号 2nm / PEP / 301 / 17）
    for w in re.findall(r"[A-Za-z0-9\u00c0-\u024f][A-Za-z0-9\u00c0-\u024f.\-]{1,}", qn):
        w_clean = w.strip(".-")
        if len(w_clean) >= 2:
            out.append(w_clean)
    # 空白切分的中日韩片段（对超长中文连续串拆出首尾关键双字词，提升召回稳健性）
    for seg in re.findall(r"[\u3040-\u30ff\u4e00-\u9fff]{2,12}", qn):
        out.append(seg)
        if len(seg) >= 5 and re.fullmatch(r"[\u4e00-\u9fff]+", seg):
            out.append(seg[:2])
            out.append(seg[-2:])
    seen: set[str] = set()
    dedup: list[str] = []
    for tok in out:
        k = tok.lower()
        if k not in seen:
            seen.add(k)
            dedup.append(tok)
    return dedup[:14]


def needles_from(summary: dict) -> list[str]:
    """从事件摘要里取出用于相关性判断的关键词（标题词 + 实体 + 关键数字）"""
    title = summary.get("title") or ""
    out = query_tokens(title)[:10]
    out += [e for e in (summary.get("entities") or []) if len(str(e)) >= 2][:6]
    seen: set[str] = set()
    final: list[str] = []
    for x in out:
        k = str(x).lower()
        if k in seen:
            continue
        seen.add(k)
        final.append(str(x))
    return final[:14]
