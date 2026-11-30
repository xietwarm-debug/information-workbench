"""registry.py — 来源身份模型与数据治理原语（Stage E）。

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

**v0.6.2 Phase C（审计 ID-02）**：机构解析不再是"研究侧自有的一套规则"。
`organization_id_for()` / `organization_slug()` / `is_platform_domain()` 现在都转调
`backend/app/identity_service/`（**全项目唯一实现**），后者读同一份版本化规则文件
`config/source_identity.rules.v1.json`。平台域名列表、通用法律后缀、语言 / 名称别名、
机构 alias 全部来自文件，本文件**不再硬编码任何平台域名**。

为什么要用 `importlib` 按文件路径加载：`se_v06` 是研究侧独立包（不依赖 backend 应用
包，也不安装 SQLAlchemy），但"规则引擎"必须只有一份实现。`identity_service/rules.py`
与 `identity_service/resolver.py` 只依赖标准库，于是这里按路径加载它们（不改
`sys.path`、不 import `app`），既保证单一实现，又保持研究侧可独立运行。
"""
from __future__ import annotations

import base64
import hashlib
import importlib.util
import re
import sys
import types
import unicodedata
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Iterable
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# ---------------------------------------------------------------------------
# 0. 加载唯一规则引擎（backend/app/identity_service/{rules,resolver}.py）
# ---------------------------------------------------------------------------

_PKG_NAME = "iw_identity_service"


def _engine() -> tuple[types.ModuleType, types.ModuleType]:
    """按文件路径加载 `identity_service.rules` / `.resolver`（同一实现，无副本）。"""
    mod = sys.modules.get(_PKG_NAME + ".resolver")
    if mod is not None:
        return sys.modules[_PKG_NAME + ".rules"], mod
    pkg_dir = Path(__file__).resolve().parents[5] / "backend" / "app" / "identity_service"
    if not (pkg_dir / "resolver.py").exists():
        raise RuntimeError(
            "找不到来源身份解析服务的唯一实现：%s（se_v06.registry 不再自带一份）" % pkg_dir)
    pkg = types.ModuleType(_PKG_NAME)
    pkg.__path__ = [str(pkg_dir)]          # 让 resolver.py 里的 `from . import rules` 生效
    sys.modules[_PKG_NAME] = pkg
    for name in ("rules", "resolver"):
        full = "%s.%s" % (_PKG_NAME, name)
        spec = importlib.util.spec_from_file_location(full, str(pkg_dir / ("%s.py" % name)))
        module = importlib.util.module_from_spec(spec)
        sys.modules[full] = module
        setattr(pkg, name, module)
        spec.loader.exec_module(module)
    return sys.modules[_PKG_NAME + ".rules"], sys.modules[_PKG_NAME + ".resolver"]


RULES, RESOLVER = _engine()

# ---------------------------------------------------------------------------
# 1. 域名与 URL 规范化（唯一实现：identity_service.rules）
# ---------------------------------------------------------------------------

MULTI_SUFFIXES = RULES.MULTI_SUFFIXES
TRACKING_PARAMS = RULES.TRACKING_PARAMS
DEFAULT_PORTS = RULES.DEFAULT_PORTS
INDEX_FILES = RULES.INDEX_FILES


def registrable_domain(host: str) -> str:
    """尽力而为的 eTLD+1。用于镜像发现与层级比较。"""
    return RULES.registrable_domain(host)


def host_of(url: str) -> str:
    return RULES.host_of(url)


def normalize_url(url: str, keep_query: bool = True) -> str:
    """
    规范化：
      * scheme/host 小写，去默认端口，去 userinfo
      * 去 fragment
      * 丢弃跟踪参数，其余查询参数排序（保留可判定的语义参数）
      * 去 index.html / default.aspx 之类默认文档
      * 路径百分号编码规范化，合并重复斜杠，统一尾斜杠（无扩展名时去掉）
    """
    return RULES.normalize_url(url, keep_query=keep_query)


def url_key(url: str) -> str:
    """用于去重比较的最终键（含 scheme 归一：http/https 视为同一资源）。"""
    return RULES.url_key(url)


# ---------------------------------------------------------------------------
# 2. 稳定 ID 生成
# ---------------------------------------------------------------------------

ID_PREFIX = RULES.ID_PREFIX


def _digest(text: str, n_bytes: int = 10) -> str:
    return RULES.digest(text, n_bytes)


def make_id(kind: str, *parts: str) -> str:
    """
    规则：<prefix>_<base32(sha256(规范化连接串))[:16]>
      * kind 决定前缀；
      * parts 必须是稳定且可复算的自然键。
    """
    return RULES.make_id(kind, *parts)


# ---------------------------------------------------------------------------
# 2b. 平台域名与机构键（v0.6.1 P0-1 → v0.6.2 ID-02：改由规则文件提供）
# ---------------------------------------------------------------------------
#: 平台型（多租户）主机列表本身在 `config/source_identity.rules.v1.json` 的
#: `platform_domains` 里——**唯一真源**。这里只暴露只读视图，供既有调用方
#: （`research/v0.6.1/fusion/fuse.py` 等）继续使用，且**不得**在本文件另写一份。
PLATFORM_DOMAINS = RULES.platform_domains()


def _host_key(host: str) -> str:
    """去掉 `www.` / `m.` 前缀后的主机名（`www.gov.uk` → `gov.uk`）。"""
    h = (host or "").strip().strip(".").lower()
    for prefix in ("www.", "m."):
        if h.startswith(prefix) and len(h) > len(prefix):
            h = h[len(prefix):]
    return h


def is_platform_domain(domain_or_host: str) -> bool:
    """该域名是否属于平台型（多租户）主机（口径来自规则文件，只做精确命中）。"""
    return RULES.load().is_platform_domain(domain_or_host)


#: 机构名里的通用法律形式后缀（不承载区分度，进机构键前一律丢掉）——同样来自规则文件。
LEGAL_FORM_SUFFIXES = RULES.load().legal_form_suffixes


def organization_slug(legal_name: str) -> str:
    """机构名 → 机构键 slug（v0.6.1 审计 P0-1；v0.6.2 起规则来自规则文件）。

    归一化：NFKC + 小写；非 [0-9a-z一-龥] 折成 `-`；丢结尾通用法律形式；拼接。
    返回值**不含 `.`**，所以不会和"域名键"撞号。
    """
    return RULES.organization_slug(legal_name, RULES.load().legal_form_suffixes)


def organization_id_for(legal_name: str, homepage: str = "") -> str:
    """机构 ID = 机构身份键的摘要（**唯一实现**在 `identity_service.resolver`）。

    v0.6.2 起研究侧与生产侧调用的是同一个函数体，因此同一输入必得同键（审计 ID-02）：
      * 域名命中注册表里**唯一**机构声明的域名 → 该机构（含 extra_domains）；
      * 否则名称/别名命中注册表 → 该机构；
      * 平台域或无域名 → `organization_slug(名称)` 键（平台域名**不得**作为机构键）；
      * 其余新域名 → 域名键，并标 `needs_review`。
    完整理由与状态见 `resolver.resolve_organization()` 的 docstring。
    """
    return RESOLVER.resolve_organization(legal_name, homepage).organization_id


def organization_resolution(legal_name: str, homepage: str = "", **kwargs):
    """带规则名 / 状态 / 证据的完整解析结果（研究侧复核脚本用）。"""
    return RESOLVER.resolve_organization(legal_name, homepage, **kwargs)


def publisher_id_for(name: str, homepage: str = "") -> str:
    return RESOLVER.resolve_publisher(name, homepage).publisher_key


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
