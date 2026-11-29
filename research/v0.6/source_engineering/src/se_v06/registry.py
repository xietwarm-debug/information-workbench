"""
registry.py — 来源身份模型与数据治理原语（Stage E）。

六层身份（任务书 §8 要求的最小集合）：
    organization_id : 机构（母体，独立性计算的第一层）
    publisher_id    : 发布主体（机构内实际对外发布/署名的主体，含子公司、国家分部）
    source_id       : 采集入口（一个可轮询的端点／一个数据流）
    channel_id      : 入口下的栏目/语种/分类通道
    source_group_id : 独立性分组（镜像、转载、多语种、多库收录归入同一组）
    material_id     : 单条材料（文章、公告、论文记录、数据文件）

关键约定：
  * 独立性计数用 source_group_id（事件级）与 organization_id（信号级）双口径；
  * source_id 只管"从哪里取"，绝不参与独立性判断；
  * 同一端点不得挂在两个 publisher 下（校验函数会报 conflict）。
"""
from __future__ import annotations

import base64
import hashlib
import re
import unicodedata
from dataclasses import dataclass, field, asdict
from typing import Iterable
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# ---------------------------------------------------------------------------
# 1. 域名与 URL 规范化
# ---------------------------------------------------------------------------

# 常见多段公共后缀（不引入 PSL 依赖，覆盖本实验样本集所需）
MULTI_SUFFIXES = {
    "gov.cn", "edu.cn", "ac.cn", "org.cn", "net.cn", "com.cn", "mil.cn",
    "co.uk", "org.uk", "ac.uk", "gov.uk", "nhs.uk", "me.uk", "net.uk",
    "com.au", "net.au", "org.au", "edu.au", "gov.au",
    "co.jp", "or.jp", "ac.jp", "go.jp", "ne.jp", "lg.jp",
    "co.kr", "or.kr", "ac.kr", "go.kr",
    "com.hk", "org.hk", "gov.hk", "edu.hk",
    "com.tw", "org.tw", "gov.tw", "edu.tw",
    "com.sg", "gov.sg", "edu.sg",
    "co.in", "gov.in", "ac.in",
    "com.br", "gov.br", "org.br",
    "com.mx", "gob.mx",
    "co.za", "gov.za",
    "gv.at", "ac.at", "or.at",
    "admin.ch", "gouv.fr", "asso.fr",
    "com.tr", "gov.tr",
    "com.ru", "gov.ru",
    "go.th", "or.th",
    "gov.sa", "com.sa",
    "gov.ae",
    "gc.ca", "on.ca", "qc.ca",
    "govt.nz", "co.nz", "org.nz",
    "gov.ie",
    "europa.eu", "ec.europa.eu",
}

TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "utm_id",
    "fbclid", "gclid", "yclid", "msclkid", "mc_cid", "mc_eid", "_ga", "_gl",
    "spm", "ref", "ref_src", "referrer", "from", "share_token", "wt.mc_id",
}

DEFAULT_PORTS = {"http": "80", "https": "443"}
INDEX_FILES = {"index.html", "index.htm", "index.php", "default.aspx", "default.html",
               "default.asp", "index.jsp"}


def registrable_domain(host: str) -> str:
    """尽力而为的 eTLD+1。用于镜像发现与层级比较。"""
    host = (host or "").strip().strip(".").lower()
    if not host:
        return ""
    if re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", host):
        return host
    parts = host.split(".")
    if len(parts) <= 2:
        return host
    two = ".".join(parts[-2:])
    three = ".".join(parts[-3:])
    if two in MULTI_SUFFIXES:
        return three
    return two


def host_of(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def normalize_url(url: str, keep_query: bool = True) -> str:
    """
    规范化：
      * scheme/host 小写，去默认端口，去 userinfo
      * 去 fragment
      * 丢弃跟踪参数，其余查询参数排序（保留可判定的语义参数）
      * 去 index.html / default.aspx 之类默认文档
      * 路径百分号编码规范化，合并重复斜杠，统一尾斜杠（无扩展名时去掉）
    """
    if not url or not url.strip():
        return ""
    url = url.strip()
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.\-]*://", url):
        url = "https://" + url
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower().rstrip(".")
    if not host:
        return ""
    try:
        host = host.encode("idna").decode("ascii") if any(ord(c) > 127 for c in host) else host
    except UnicodeError:
        pass
    port = parts.port
    netloc = host if not port or str(port) == DEFAULT_PORTS.get(scheme) else "%s:%d" % (host, port)

    path = parts.path or "/"
    path = re.sub(r"/{2,}", "/", path)
    segments = [s for s in path.split("/") if s]
    if segments and segments[-1].lower() in INDEX_FILES:
        segments = segments[:-1]
        path = "/" + "/".join(segments) + "/" if segments else "/"
    else:
        path = "/" + "/".join(segments)
        if not segments:
            path = "/"
        elif "." not in segments[-1] and not path.endswith("/"):
            path = path + "/"

    query = ""
    if keep_query and parts.query:
        pairs = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
                 if k.lower() not in TRACKING_PARAMS]
        pairs.sort()
        query = urlencode(pairs, doseq=True)

    return urlunsplit((scheme, netloc, path, query, ""))


def url_key(url: str) -> str:
    """用于去重比较的最终键（含 scheme 归一：http/https 视为同一资源）。"""
    n = normalize_url(url)
    if not n:
        return ""
    parts = urlsplit(n)
    return urlunsplit(("", parts.netloc, parts.path, parts.query, ""))


# ---------------------------------------------------------------------------
# 2. 稳定 ID 生成
# ---------------------------------------------------------------------------

ID_PREFIX = {
    "organization": "org",
    "publisher": "pub",
    "source": "src",
    "channel": "chn",
    "group": "grp",
    "material": "mat",
}


def _digest(text: str, n_bytes: int = 10) -> str:
    return base64.b32encode(hashlib.sha256(text.encode("utf-8")).digest()[:n_bytes]).decode("ascii").lower()


def make_id(kind: str, *parts: str) -> str:
    """
    规则：<prefix>_<base32(sha256(规范化连接串))[:16]>
      * kind 决定前缀；
      * parts 必须是稳定且可复算的自然键（例：source 用 normalize_url(endpoint)，
        organization 用 registrable_domain + 官方名小写，channel 用 source_id + 栏目 slug）。
    调用方负责传入规范化后的键。
    """
    if kind not in ID_PREFIX:
        raise ValueError("unknown id kind: %s" % kind)
    key = "|".join(p.strip().lower() for p in parts if p is not None)
    if not key:
        raise ValueError("empty id key for %s" % kind)
    return "%s_%s" % (ID_PREFIX[kind], _digest(key, 10)[:16])


# ---------------------------------------------------------------------------
# 2b. 平台域名与机构键（v0.6.1 审计 P0-1 修复）
# ---------------------------------------------------------------------------
#: 平台型域名：域名是**多租户主机**，同一域名下住着互不相干的机构，
#: 因此「同 registrable domain」绝不等于「同机构」。唯一真源是本常量——
#: `research/v0.6.1/fusion/fuse.py` 直接引用它，不再各自维护一份。
#:
#: 判定口径（见 is_platform_domain）：只认 **registrable domain 精确命中**
#: （先去掉 `www.` / `m.` 前缀，因为本文件的 MULTI_SUFFIXES 会把 `www.gov.uk`
#: 算成三段）。绝不做「后缀包含」匹配——`customs.gov.cn`、`ons.gov.uk`
#: 这类子域是**单一机构的门户**，把它们当平台会把一家机构拆成多家（方向二失真）。
PLATFORM_DOMAINS = frozenset({
    # 代码/内容托管
    "github.com", "github.io", "githubusercontent.com", "gitlab.com", "bitbucket.org",
    "readthedocs.io", "pages.dev", "netlify.app", "vercel.app", "sourceforge.net",
    # 内容发布平台
    "medium.com", "substack.com", "wordpress.com", "blogspot.com", "notion.site",
    "tumblr.com", "wixsite.com", "webflow.io",
    # 学术仓储/预印本（多主体共用同一主机）。注意：`openalex.org` 这类"机构自建的
    # 索引站"**不进来**——它只承载自家机构（OpenAlex=OurResearch），当平台会把一家
    # 机构拆成两家（方向二失真），这是本项目明确要避免的另一半错误。
    "zenodo.org", "figshare.com", "osf.io", "arxiv.org", "huggingface.co",
    "openreview.net",
    # 社交/视频
    "youtube.com", "x.com", "twitter.com", "linkedin.com",
    # 多机构共用的政府/国际组织门户（同一主机承载若干互不隶属的机构）
    "ec.europa.eu", "europa.eu", "gov.uk", "gov.cn", "gov.br", "go.jp", "gov.au",
    "gc.ca", "gov.in", "gov.sg", "gov.hk", "nasa.gov", "who.int", "worldbank.org",
    "un.org", "wikipedia.org",
})


def _host_key(host: str) -> str:
    """去掉 `www.` / `m.` 前缀后的主机名（`www.gov.uk` → `gov.uk`）。"""
    h = (host or "").strip().strip(".").lower()
    for prefix in ("www.", "m."):
        if h.startswith(prefix) and len(h) > len(prefix):
            h = h[len(prefix):]
    return h


def is_platform_domain(domain_or_host: str) -> bool:
    """该域名是否属于平台型（多租户）主机。传入 host 或 registrable domain 都可。

    只做精确命中：`github.com`、`raw.githubusercontent.com`（registrable=github.com）
    命中；`customs.gov.cn` 不命中。
    """
    key = _host_key(domain_or_host)
    if not key:
        return False
    return key in PLATFORM_DOMAINS or registrable_domain(key) in PLATFORM_DOMAINS


#: 机构名里的通用法律形式后缀（不承载区分度，进机构键前一律丢掉）。
LEGAL_FORM_SUFFIXES = frozenset({
    "inc", "incorporated", "ltd", "limited", "gmbh", "co", "corp", "corporation",
    "llc", "plc", "ag", "sa", "sas", "bv", "nv", "pty", "oy", "ab", "as", "srl",
    "spa", "kk", "kg", "se", "sl", "sro",
})


def organization_slug(legal_name: str) -> str:
    """机构名 → 机构键 slug（v0.6.1 审计 P0-1）。

    归一化规则（写死在这里，数据修正脚本 `research/v0.6.1/fixes/fix_org_identity.py`
    复用同一函数，不许另写一份）：
      1. NFKC + 小写；非 [0-9a-z一-龥] 一律折成 `-`（即"去标点、折叠空白"）；
      2. 按 `-` 切词，丢掉结尾的通用法律形式（inc/ltd/gmbh/co/corp/llc/plc/ag/sa/…）；
      3. 拼接（不留分隔符）作为键。
    复用本文件的 `slugify()`（同一套 NFKC/小写/去标点规则），只是把它的连字符去掉：
    slugify 是**通道** slug（连字符可读、60 字符截断），机构键要的是紧凑串。
    返回值**不含 `.`**，所以不会和"域名键"撞号（见 organization_id_for 注释）。
    """
    raw = (legal_name or "").strip()
    if not raw:
        return ""
    tokens = [t for t in slugify(raw).split("-") if t]
    while tokens and tokens[-1] in LEGAL_FORM_SUFFIXES:
        tokens.pop()
    return "".join(tokens)


def organization_id_for(legal_name: str, homepage: str = "") -> str:
    """机构 ID = 机构身份键的摘要。**平台域名不得作为机构键。**

    v0.6 原实现是 `make_id("organization", dom or name)`：只要给了 homepage，
    机构键就是 registrable domain。实测后果（审计 §3.3）：
      * 方向一（把不同机构并成一家）：21 个 org 以平台域为键，
        `github.com` 一个 org 装了 9 个 publisher（Alibaba/Baidu/DeepSeek/GitHub/
        MCP/PyTorch-Meta/MITRE/Ecma/Hugging Face）；`www.gov.uk` 把 CMA/MHRA/GDS
        并成一家；`ec.europa.eu` 把 EC/Eurostat/DG COMP 并成一家；
      * 方向二（把同一机构拆开）：有 homepage/无 homepage 的二选一回退，
        同一 publisher 落到多个 org（Publications Office 3 个、CNCF 2 个…）。

    v0.6.1 规则（两方向都收口到"同一个自然键"）：
      1. registrable domain 存在 **且** 不是平台域 → 用域名作键（机构自有的主机，
         `customs.gov.cn`、`ons.gov.uk` 这类单机构门户照旧按域名归并，不会被拆开）；
      2. 否则（没有 homepage，或域名是平台域）→ 用 `organization_slug(legal_name)`
         作键。**这是唯一键**：同一 publisher 无论有没有 homepage、homepage 是不是
         平台域，只要名字归一化后相同，就落到同一个 org（方向二因此收敛）。
    键字符串永远不会既有 `.`（域名键）又是纯 slug（slug 里没有 `.`），两类键不会撞号。
    """
    dom = registrable_domain(host_of(homepage)) if homepage else ""
    if dom and not is_platform_domain(dom):
        return make_id("organization", dom)
    slug = organization_slug(legal_name)
    if slug:
        return make_id("organization", slug)
    # 兜底：既无可用域名又无名（脏数据）——保持与 v0.6 完全一致的行为，绝不静默造 NULL
    return make_id("organization", dom or re.sub(r"\s+", "", legal_name or ""))


def publisher_id_for(name: str, homepage: str = "") -> str:
    dom = registrable_domain(host_of(homepage)) if homepage else ""
    return make_id("publisher", dom or name, name)


def source_id_for(endpoint: str) -> str:
    return make_id("source", url_key(endpoint) or normalize_url(endpoint))


def channel_id_for(source_id: str, channel_slug: str) -> str:
    return make_id("channel", source_id, channel_slug)


def source_group_id_for(*keys: str) -> str:
    return make_id("group", *keys)


def material_id_for(canonical_url: str, published_date: str | None = None) -> str:
    """
    材料 ID：优先 URL；同一 URL 不同日期视为同一材料（更新覆盖）。
    无 URL 时（纯 PDF/附件）用 发布者+标题+日期 兜底，调用方需显式传 key。
    """
    k = url_key(canonical_url) or canonical_url
    return make_id("material", k, published_date or "")


# ---------------------------------------------------------------------------
# 3. 来源记录
# ---------------------------------------------------------------------------

SOURCE_KINDS = (
    "rss", "atom", "json_api", "xml_api", "open_data", "html_list", "html_detail",
    "pdf_doc", "sitemap", "js_render", "calendar", "email", "manual_only",
)

ACCESS_MODES = ("open", "free_key", "institutional", "manual", "blocked", "unknown")

STATUSES = ("candidate", "probed", "verified", "active", "degraded", "suspended", "dead", "retired")

# 状态迁移白名单：任何不在表内的迁移都必须人工复核
STATUS_TRANSITIONS = {
    "candidate": {"probed", "retired"},
    "probed": {"verified", "likely_dead", "retired", "candidate"},
    "verified": {"active", "degraded", "suspended", "dead", "retired"},
    "active": {"degraded", "suspended", "dead", "retired"},
    "degraded": {"active", "suspended", "dead", "retired"},
    "suspended": {"active", "dead", "retired"},
    "dead": {"retired", "verified"},
    "retired": set(),
    "likely_dead": {"dead", "verified", "retired"},
}


@dataclass
class SourceRecord:
    # ---- 身份 ----
    source_id: str
    organization_id: str
    publisher_id: str
    channel_id: str | None = None
    source_group_id: str | None = None
    # ---- 描述 ----
    display_name: str = ""
    publisher_name: str = ""
    organization_name: str = ""
    country: str = ""
    languages: list[str] = field(default_factory=list)
    domain_category: str = ""
    # ---- 接入 ----
    endpoint: str = ""
    endpoint_kind: str = "rss"
    alt_endpoints: list[str] = field(default_factory=list)
    access_mode: str = "unknown"
    auth_notes: str = ""
    # ---- 治理 ----
    status: str = "candidate"
    independence_key: str = ""          # 默认 = organization_id
    group_reason: str = ""
    legal_notes: str = ""
    robots_status: str = "unknown"
    quality_score: float | None = None
    quality_tier: str | None = None
    last_probe_at: str | None = None
    evidence: list[str] = field(default_factory=list)
    notes: str = ""

    def to_dict(self) -> dict:
        d = asdict(self)
        d["independence_key"] = self.independence_key or self.organization_id
        d["source_group_id"] = self.source_group_id or self.source_id
        d["channel_id"] = self.channel_id or self.source_id
        return d


# ---------------------------------------------------------------------------
# 4. 去重与关联机构发现
# ---------------------------------------------------------------------------

def find_duplicate_endpoints(records: Iterable[SourceRecord]) -> list[dict]:
    """同一 URL 规范化后落在多个 source 上的情况。"""
    seen: dict[str, list[str]] = {}
    for r in records:
        k = url_key(r.endpoint)
        if k:
            seen.setdefault(k, []).append(r.source_id)
    return [{"url_key": k, "source_ids": v} for k, v in seen.items() if len(set(v)) > 1]


def find_identity_conflicts(records: Iterable[SourceRecord]) -> list[dict]:
    """同一 source_id 绑定了不同 publisher_id / organization_id。"""
    bound: dict[str, set] = {}
    for r in records:
        bound.setdefault(r.source_id, set()).add((r.publisher_id, r.organization_id))
    return [{"source_id": sid, "bindings": sorted(v)} for sid, v in bound.items() if len(v) > 1]


def find_mirror_candidates(records: Iterable[SourceRecord], feed_titles: dict[str, str] | None = None) -> list[dict]:
    """
    镜像 / 转载候选发现（供人工复核，不做自动合并）：
      R1 同一 registrable domain 的多个 source → 同机构多入口
      R2 不同 domain 但 feed 标题高度相似（>=0.85）→ 转载/镜像嫌疑
      R3 端点 URL 仅在 host 上不同，路径完全一致 → 明显镜像站
    """
    recs = list(records)
    out: list[dict] = []
    by_dom: dict[str, list[str]] = {}
    for r in recs:
        d = registrable_domain(host_of(r.endpoint))
        by_dom.setdefault(d, []).append(r.source_id)
    for d, ids in by_dom.items():
        if len(ids) > 1:
            out.append({"rule": "R1_same_registrable_domain", "domain": d,
                        "source_ids": sorted(set(ids)),
                        "action": "same_organization_candidate"})

    if feed_titles:
        from difflib import SequenceMatcher
        keys = [(sid, t) for sid, t in feed_titles.items() if t]
        for i in range(len(keys)):
            for j in range(i + 1, len(keys)):
                a, ta = keys[i]
                b, tb = keys[j]
                if not ta or not tb:
                    continue
                ratio = SequenceMatcher(None, ta.lower(), tb.lower()).ratio()
                if ratio >= 0.85:
                    out.append({"rule": "R2_similar_feed_title", "source_ids": [a, b],
                                "similarity": round(ratio, 3),
                                "titles": [ta[:80], tb[:80]],
                                "action": "syndication_or_mirror_review"})

    by_path: dict[str, list[str]] = {}
    for r in recs:
        parts = urlsplit(normalize_url(r.endpoint))
        by_path.setdefault(parts.path + ("?" + parts.query if parts.query else ""), []).append(
            "%s|%s" % (parts.netloc, r.source_id))
    for path, items in by_path.items():
        hosts = {i.split("|")[0] for i in items}
        if len(hosts) > 1:
            out.append({"rule": "R3_same_path_different_host", "path": path,
                        "entries": items, "action": "mirror_site_candidate"})
    return out


# ---------------------------------------------------------------------------
# 5. 独立性计数（保护 v0.5 的弱信号去偏置）
# ---------------------------------------------------------------------------

def independence_count(records: Iterable[dict], level: str = "group") -> int:
    """
    level="group": 按 source_group_id 计数（事件级独立性）
    level="org"  : 按 organization_id 计数（信号级独立性，最保守）
    传入的 records 可以是 dict 或 SourceRecord.to_dict()。
    """
    keys = set()
    for r in records:
        if level == "org":
            keys.add(r.get("organization_id") or r.get("publisher_id"))
        else:
            keys.add(r.get("source_group_id") or r.get("source_id"))
    keys.discard(None)
    keys.discard("")
    return len(keys)


def inflation_report(records: Iterable[dict]) -> dict:
    """
    来源扩充前后的独立性膨胀评估：
      已收录入口数 vs 独立机构数 vs 独立分组数
    """
    recs = list(records)
    return {
        "source_count": len(recs),
        "publisher_count": len({r.get("publisher_id") for r in recs if r.get("publisher_id")}),
        "organization_count": len({r.get("organization_id") for r in recs if r.get("organization_id")}),
        "group_count": len({(r.get("source_group_id") or r.get("source_id")) for r in recs}),
        "naive_inflation_ratio": round(len(recs) / max(1, len({r.get("organization_id") for r in recs if r.get("organization_id")})), 2),
    }


# ---------------------------------------------------------------------------
# 6. 来源质量评分（0-100，六维加权）
# ---------------------------------------------------------------------------

QUALITY_WEIGHTS = {
    "access": 0.25,       # 采集可达性（协议稳定、无认证、无 JS 依赖）
    "metadata": 0.20,     # 元数据完整度（标题/日期/作者/结构化字段）
    "freshness": 0.15,    # 更新规律与时效
    "authority": 0.20,    # 机构权威性与一手性
    "stability": 0.10,    # 长期可用性证据（多次探测一致）
    "legal": 0.10,        # 条款与许可清晰度
}


def quality_score(dims: dict[str, float]) -> tuple[float, str]:
    """dims 每个维度 0-1，缺失按 0 计并记录在返回值外。"""
    total = 0.0
    for k, w in QUALITY_WEIGHTS.items():
        v = dims.get(k)
        v = 0.0 if v is None else max(0.0, min(1.0, float(v)))
        total += w * v
    score = round(total * 100, 1)
    if score >= 80:
        tier = "A"
    elif score >= 65:
        tier = "B"
    elif score >= 50:
        tier = "C"
    elif score >= 30:
        tier = "D"
    else:
        tier = "E"
    return score, tier


def slugify(text: str) -> str:
    t = unicodedata.normalize("NFKC", text or "").strip().lower()
    t = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "-", t)
    return t.strip("-")[:60] or "channel"
