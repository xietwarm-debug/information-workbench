"""
identity.py —— 六层来源身份的纯函数原语（URL 规范化 / 稳定 ID / 独立性计数 / 质量分）

为什么单独成文件：
- 这些函数是 v0.6 全链路（导入校验、探测、调度、事件独立性、导出）的公共底座，
  任何一处口径不一致都会让 07/08 交付物与库内数据不可比（architecture_v06 附录 B）。
- 因此这里**逐字移植** `research/v0.6/source_engineering/src/se_v06/registry.py` 的实现，
  不做“优化”。已用 `tests/test_v06_registry.py::test_identity_parity_*` 对 20+ 用例逐值对拍；
  一旦有人改动这里的算法，对拍测试会立刻失败。
- 纯函数、无 DB 依赖，便于在导入 dry-run（不碰库）时复用。
"""
from __future__ import annotations

import base64
import hashlib
import re
import unicodedata
from typing import Iterable
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# ---------------------------------------------------------------------------
# 1. 域名与 URL 规范化（与 se_v06.registry 逐值一致）
# ---------------------------------------------------------------------------

# 常见多段公共后缀（不引入 PSL 依赖，覆盖实验样本集所需）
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
    """尽力而为的 eTLD+1。用于镜像发现与机构层级比较。"""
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
    """去重比较用的最终键（scheme 归一：http/https 视为同一资源）。"""
    n = normalize_url(url)
    if not n:
        return ""
    parts = urlsplit(n)
    return urlunsplit(("", parts.netloc, parts.path, parts.query, ""))


# ---------------------------------------------------------------------------
# 2. 稳定可复算 ID
# ---------------------------------------------------------------------------

ID_PREFIX = {
    "organization": "org",
    "publisher": "pub",
    "source": "src",
    "channel": "chn",
    "group": "grp",
    "material": "mat",
    "review": "rvw",
    "probe": "prb",
    "import": "imp",
}


def _digest(text: str, n_bytes: int = 10) -> str:
    return base64.b32encode(
        hashlib.sha256(text.encode("utf-8")).digest()[:n_bytes]).decode("ascii").lower()


def make_id(kind: str, *parts: str) -> str:
    """<prefix>_<base32(sha256(规范化连接串))[:16]>；parts 必须是稳定可复算的自然键。"""
    if kind not in ID_PREFIX:
        raise ValueError("unknown id kind: %s" % kind)
    key = "|".join(p.strip().lower() for p in parts if p is not None)
    if not key:
        raise ValueError("empty id key for %s" % kind)
    return "%s_%s" % (ID_PREFIX[kind], _digest(key, 10)[:16])


def organization_id_for(legal_name: str, homepage: str = "") -> str:
    dom = registrable_domain(host_of(homepage)) if homepage else ""
    return make_id("organization", dom or re.sub(r"\s+", "", legal_name))


def publisher_id_for(name: str, homepage: str = "") -> str:
    dom = registrable_domain(host_of(homepage)) if homepage else ""
    return make_id("publisher", dom or name, name)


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
    t = unicodedata.normalize("NFKC", text or "").strip().lower()
    t = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "-", t)
    return t.strip("-")[:60] or "channel"


# ---------------------------------------------------------------------------
# 3. 独立性计数（保护弱信号去偏置：同一机构/同一材料流只算一次）
# ---------------------------------------------------------------------------

def independence_count(records: Iterable[dict], level: str = "group") -> int:
    """
    level="group": 按 source_group_id 计数（事件级独立性）
    level="org"  : 按 organization_id 计数（信号级独立性，最保守）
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
