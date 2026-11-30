"""
identity.py —— 六层来源身份的生产侧门面（URL 规范化 / 稳定 ID / 独立性计数 / 质量分）

**v0.6.2 Phase C 的重要变化（审计 ID-02）**：
  这里过去有一份**逐字重复**的 `se_v06/registry.py` 实现，并且 `organization_id_for()`
  只按 registrable domain 定机构键 —— 于是"同一输入两端不同键"（生产合并 GitHub 租户、
  研究侧拆开；平台域当机构）。
  现在：归一化原语与机构解析**只有一份实现**，在 `app/identity_service/`：
    * `identity_service.rules`    —— 读唯一规则文件 `config/source_identity.rules.v1.json`
      （平台域名表、通用法律后缀、语言/名称别名、机构 alias 都在文件里，不再硬编码）；
    * `identity_service.resolver` —— `resolve_organization / resolve_publisher /
      resolve_material / classify_reference / resolve_independence`。
  本模块保留原有函数名与签名（导入/探测/调度/导出全链路都在用），内部一律转调上面那份，
  因此 `identity.organization_id_for(...) == se_v06.registry.organization_id_for(...)`
  对任何输入都成立（`backend/tests/test_v062_identity.py` 逐项对拍）。

纯函数、无 DB 依赖，便于在导入 dry-run（不碰库）时复用。
"""
from __future__ import annotations

from typing import Iterable

from ..identity_service import resolver as _resolver
from ..identity_service import rules as _rules

# ---------------------------------------------------------------------------
# 1. 域名与 URL 规范化（唯一实现见 identity_service.rules）
# ---------------------------------------------------------------------------

MULTI_SUFFIXES = _rules.MULTI_SUFFIXES
TRACKING_PARAMS = _rules.TRACKING_PARAMS
DEFAULT_PORTS = _rules.DEFAULT_PORTS
INDEX_FILES = _rules.INDEX_FILES
ID_PREFIX = _rules.ID_PREFIX


def registrable_domain(host: str) -> str:
    """尽力而为的 eTLD+1。用于镜像发现与机构层级比较。"""
    return _rules.registrable_domain(host)


def host_of(url: str) -> str:
    return _rules.host_of(url)


def normalize_url(url: str, keep_query: bool = True) -> str:
    """规范化：scheme/host 小写、去默认端口、去 fragment、丢跟踪参数、去 index.html。"""
    return _rules.normalize_url(url, keep_query=keep_query)


def url_key(url: str) -> str:
    """去重比较用的最终键（scheme 归一：http/https 视为同一资源）。"""
    return _rules.url_key(url)


# ---------------------------------------------------------------------------
# 2. 稳定可复算 ID
# ---------------------------------------------------------------------------


def _digest(text: str, n_bytes: int = 10) -> str:
    return _rules.digest(text, n_bytes)


def make_id(kind: str, *parts: str) -> str:
    """`<prefix>_<base32(sha256(规范化连接串))[:16]>`；parts 必须是稳定可复算的自然键。"""
    return _rules.make_id(kind, *parts)


def organization_id_for(legal_name: str, homepage: str = "") -> str:
    """机构 ID。**v0.6.2 起改由唯一解析服务决定**（平台域名不再当机构键）。

    与 v0.6.1 的差别：v0.6.1 这里有自己的一套 `dom or slug` 规则，研究侧另有一套
    （平台名单 + name slug），两边对 GitHub/gov.uk/Zenodo/arXiv 与中英文同机构给出
    **不同键**（审计 ID-02）。现在两边都调用 `identity_service.resolver.resolve_organization`。
    """
    return _resolver.resolve_organization(legal_name, homepage).organization_id


def organization_resolution(legal_name: str, homepage: str = "", **kwargs):
    """带规则名/状态/证据的完整解析结果（导入校验与迁移脚本用）。"""
    return _resolver.resolve_organization(legal_name, homepage, **kwargs)


def publisher_id_for(name: str, homepage: str = "") -> str:
    return _resolver.resolve_publisher(name, homepage).publisher_key


def source_id_for(endpoint: str) -> str:
    return make_id("source", url_key(endpoint) or normalize_url(endpoint))


def channel_id_for(source_id: str, channel_slug: str) -> str:
    return make_id("channel", source_id, channel_slug)


def group_id_for(*keys: str) -> str:
    return make_id("group", *keys)


# se_v06 的原名，保留别名以便逐字对拍与跨包调用
source_group_id_for = group_id_for


def material_id_for(canonical_url: str, published_date: str | None = None) -> str:
    k = url_key(canonical_url) or canonical_url
    return make_id("material", k, published_date or "")


def slugify(text: str) -> str:
    return _rules.slugify(text)


# ---------------------------------------------------------------------------
# 3. 独立性计数（保护弱信号去偏置：同一机构/同一材料流只算一次）
# ---------------------------------------------------------------------------


def independence_count(records: Iterable[dict], level: str = "group") -> int:
    """
    level="group": 按 source_group_id 计数（事件级独立性）
    level="org"  : 按 organization_id 计数（信号级独立性，最保守）

    注意：升级到**角色感知**的独立性请用
    `identity_service.resolver.resolve_independence()` + `count_independent()`
    ——索引/聚合/镜像/转载角色在那边不计独立来源（审计 ID-03）。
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
    """来源扩充前后的独立性膨胀评估：入口数 vs 独立机构数 vs 独立分组数。"""
    recs = list(records)
    return {
        "source_count": len(recs),
        "publisher_count": len({r.get("publisher_id") for r in recs if r.get("publisher_id")}),
        "organization_count": len({r.get("organization_id") for r in recs
                                   if r.get("organization_id")}),
        "group_count": len({(r.get("source_group_id") or r.get("source_id")) for r in recs}),
        "naive_inflation_ratio": round(
            len(recs) / max(1, len({r.get("organization_id") for r in recs
                                    if r.get("organization_id")})), 2),
    }


# ---------------------------------------------------------------------------
# 4. 质量评分（六维加权 → 0-100 分 + A-E 档）
# ---------------------------------------------------------------------------

QUALITY_WEIGHTS = {
    "access": 0.25,       # 采集可达性（协议稳定、无认证、无 JS 依赖）
    "metadata": 0.20,     # 元数据完整度（标题/日期/作者/结构化字段）
    "freshness": 0.15,    # 更新规律与时效
    "authority": 0.20,    # 机构权威性与一手性
    "stability": 0.10,    # 长期可用性证据（多次探测一致）
    "legal": 0.10,        # 条款与许可清晰度
}

# 单次探测的 stability 上限（01 文档 §2 的硬性克制：不得由单次探测抬高长期稳定性）
STABILITY_SINGLE_PROBE_CAP = 0.5


def quality_score(dims: dict[str, float]) -> tuple[float, str]:
    """dims 每个维度 0-1，缺失按 0 计。返回 (score, tier)。"""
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


def normalized_dims(dims: dict[str, float] | None) -> dict[str, float]:
    """把外部传入的六维分数裁剪到 [0,1] 并把 stability 压到单次探测上限。"""
    out: dict[str, float] = {}
    for k in QUALITY_WEIGHTS:
        v = (dims or {}).get(k)
        v = 0.0 if v is None else max(0.0, min(1.0, float(v)))
        if k == "stability":
            v = min(v, STABILITY_SINGLE_PROBE_CAP)
        out[k] = v
    return out
