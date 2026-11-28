"""
research/quality.py —— 搜索结果质量筛选（任务书 §11）

搜索排名 ≠ 信息质量。这里对每条结果做**可解释打分**（规则为主，必要时才用模型），
并给出 ACCEPT / REJECT / SKIP 三态处置与理由：
  · 内容农场 / SEO 聚合页 / 营销页 / 目录页 → 拒绝
  · 同域名已在事件证据里 → 降权（不算新增来源）
  · 官方域名（.gov/.gov.uk/.europa.eu/.int/大学/期刊/arXiv/DOI）→ 提权
  · 标题/URL 与事件无任何词面或实体交集 → 拒绝（避免同名对象）
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

# 一手/官方域名特征
OFFICIAL_TLD = (".gov", ".gov.uk", ".gov.cn", ".europa.eu", ".int", ".mil", ".edu", ".ac.uk",
                ".gouv.fr", ".bund.de", ".go.jp", ".go.kr")
OFFICIAL_HOSTS = ("europa.eu", "un.org", "worldbank.org", "imf.org", "oecd.org", "bis.org",
                  "who.int", "wto.org", "iea.org", "federalreserve.gov", "ecb.europa.eu",
                  "arxiv.org", "doi.org", "nature.com", "science.org", "sciencedirect.com",
                  "springer.com", "wiley.com", "nih.gov", "cdc.gov", "bls.gov", "bea.gov",
                  "gov.uk", "sec.gov", "nist.gov", "iso.org", "ieee.org", "w3.org")
# 低质特征
FARM_PATTERNS = re.compile(
    r"(/tag/|/category/|/author/|/page/\d|/archive|/search\?|/login|/signup|/subscribe|"
    r"utm_|/amp$|/feed$|\.pdf$)", re.I)
SPAM_HOSTS = ("pinterest.", "facebook.", "twitter.", "x.com", "instagram.", "linkedin."
              "/company", "youtube.", "reddit.", "quora.", "medium.com/@", "tiktok.")
LOW_VALUE_WORDS = ("press release distribution", "sponsored", "advertorial", "coupon",
                   "best deals", "top 10", "how to make money")


def domain_of(url: str) -> str:
    try:
        h = urlparse(url).netloc.lower()
        return h[4:] if h.startswith("www.") else h
    except Exception:  # noqa: BLE001
        return ""


def is_official(domain: str) -> bool:
    if not domain:
        return False
    if any(domain.endswith(t) for t in OFFICIAL_TLD):
        return True
    return any(domain == h or domain.endswith("." + h) for h in OFFICIAL_HOSTS)


def _overlap(needles: list[str], hay: str) -> float:
    hay = (hay or "").lower()
    if not needles or not hay:
        return 0.0
    hit = sum(1 for n in needles if n and n.lower() in hay)
    return hit / max(1, len(needles))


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

    if any(s in domain for s in SPAM_HOSTS):
        return {"score": 0.0, "decision": "REJECT", "reasons": ["社交/聚合平台，非原始来源"],
                "is_primary": False, "domain": domain}

    if FARM_PATTERNS.search(url) and not is_official(domain):
        score -= 0.15
        reasons.append("疑似栏目/归档/追踪参数页")

    low = (title or "").lower() + " " + (snippet or "").lower()
    if any(w in low for w in LOW_VALUE_WORDS):
        score -= 0.25
        reasons.append("营销/低价值内容特征")

    ov_title = _overlap(needles, (title or "") + " " + (snippet or ""))
    ov_url = _overlap(needles, url.replace("-", " ").replace("/", " "))
    rel = max(ov_title, ov_url * 0.8)
    score += 0.35 * rel
    if rel <= 0.0:
        reasons.append("与目标事件无词面交集（可能是同名对象）")
        score -= 0.25
    elif rel >= 0.34:
        reasons.append("与目标事件相关（词面重合 %.2f）" % rel)

    # 硬性相关性下限：官方域名也不能把"与查询毫无关系"的页面救回来
    # （实测：defense 类事件曾把 gov.uk 的英国签证/ETA 页面当成结果导入）
    if rel < 0.12:
        return {"score": round(max(0.0, min(1.0, score - 0.3)), 3), "decision": "REJECT",
                "reasons": reasons + ["相关性低于下限（%.2f<0.12），即使官方域名也拒绝" % rel],
                "is_primary": False, "domain": domain}

    official = is_official(domain)
    if official:
        score += 0.22 if rel >= 0.25 else 0.08     # 相关性弱时官方加成也减弱
        reasons.append("官方/学术域名")
    if domain and known_domains and domain in known_domains:
        score -= 0.12
        reasons.append("该域名已有材料（可能只是重复报道）")

    is_primary = bool(official and rel >= 0.2)
    if re.search(r"\.(pdf)$", urlparse(url).path or "", re.I):
        score += 0.12
        reasons.append("直接是原始文件（PDF）")
        is_primary = is_primary or rel >= 0.2

    if recency_days and published_at:
        try:
            from datetime import datetime, timedelta, timezone
            d0 = datetime.fromisoformat(published_at[:10])
            if (datetime.now(timezone.utc).replace(tzinfo=None) - d0).days > recency_days:
                score -= 0.08
                reasons.append("内容较旧")
        except Exception:  # noqa: BLE001
            pass

    score = max(0.0, min(1.0, score))
    if score >= 0.45 and rel >= 0.2:
        decision = "ACCEPT"
    elif score >= 0.30:
        decision = "SKIP"
    else:
        decision = "REJECT"
    if decision == "ACCEPT" and rel < 0.2:
        decision = "SKIP"
        reasons.append("相关性不足 0.2，降为跳过")
    return {"score": round(score, 3), "decision": decision, "reasons": reasons,
            "is_primary": is_primary, "domain": domain}


def query_tokens(q: str) -> list[str]:
    """从查询里取相关性线索词（英文词 ≥3 字符、中文 ≥2 字）"""
    import re as _re
    out = [w for w in _re.findall(r"[A-Za-z][A-Za-z0-9\-]{2,}", q or "")]
    out += [w for w in _re.findall(r"[\u4e00-\u9fff]{2,5}", q or "")]
    return out[:10]


def needles_from(summary: dict) -> list[str]:
    """从事件摘要里取出用于相关性判断的关键词（标题词 + 实体 + 关键数字）"""
    import re as _re
    title = summary.get("title") or ""
    out: list[str] = []
    for w in _re.findall(r"[A-Za-z][A-Za-z0-9\-]{2,}", title)[:8]:
        out.append(w)
    for run in _re.findall(r"[\u4e00-\u9fff]{2,6}", title)[:6]:
        out.append(run)
    out += [e for e in (summary.get("entities") or []) if len(e) >= 3][:6]
    seen, final = set(), []
    for x in out:
        k = x.lower()
        if k in seen:
            continue
        seen.add(k)
        final.append(x)
    return final[:12]
