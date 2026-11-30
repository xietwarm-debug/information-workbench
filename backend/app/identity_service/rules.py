"""
identity_service/rules.py —— 来源身份**规则文件**的加载与归一化原语（全项目唯一实现）

为什么有这一层（v0.6.2 审计 ID-01/ID-02 的根因）：
  * v0.6.1 里生产 `app/registry/identity.py` 按 **域名** 定机构键，研究侧
    `se_v06/registry.py` 按 **平台名单 + 名称 slug** 定键 —— 同一输入两端不同键（ID-02）；
  * 平台域名、通用法律后缀、机构 alias 各自硬编码在两处甚至三处，改一处必漏另一处；
  * 于是"审定映射"无法复现：融合交付文件与运行库 70 条 organization_id 不一致（ID-01）。

本模块只做两件事：
  1. 读**唯一的版本化规则文件** `config/source_identity.rules.v1.json`（平台域名、通用法律后缀、
     语言/名称别名、机构 alias、group 关系规则、材料规则），见 `load()`；
  2. 提供归一化原语（URL / 域名 / 名称 slug / 稳定 ID）——它们过去在
     `app/registry/identity.py` 与 `se_v06/registry.py` 各有一份**逐字重复**的实现，
     现在只在这里实现一次，两个包都从这里取（`se_v06` 用 `importlib` 按文件路径加载本模块）。

约束：本模块**只用标准库、不做相对导入、不碰数据库**——因为研究侧的 `se_v06` 需要
用 `importlib` 单独加载它（不经过 `backend` 这个包，从而不必安装 SQLAlchemy）。
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import unicodedata
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

RULES_SCHEMA = "source_identity.rules/1"
RULES_FILENAME = "source_identity.rules.v1.json"
ENV_RULES_PATH = "IW_SOURCE_IDENTITY_RULES"

# ---------------------------------------------------------------------------
# 1. URL 规范化的机器常量（协议细节，不属于"身份政策"，故留在代码里）
# ---------------------------------------------------------------------------

#: 常见多段公共后缀（不引入 PSL 依赖，覆盖样本集所需）
MULTI_SUFFIXES = frozenset({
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
})

TRACKING_PARAMS = frozenset({
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "utm_id",
    "fbclid", "gclid", "yclid", "msclkid", "mc_cid", "mc_eid", "_ga", "_gl",
    "spm", "ref", "ref_src", "referrer", "from", "share_token", "wt.mc_id",
})

DEFAULT_PORTS = {"http": "80", "https": "443"}
INDEX_FILES = frozenset({"index.html", "index.htm", "index.php", "default.aspx",
                         "default.html", "default.asp", "index.jsp"})

#: 稳定 ID 前缀（六层身份 + 材料/复核/探测/导入）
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

# ---------------------------------------------------------------------------
# 2. 归一化原语（跨包唯一实现）
# ---------------------------------------------------------------------------


def digest(text: str, n_bytes: int = 10) -> str:
    return base64.b32encode(
        hashlib.sha256(text.encode("utf-8")).digest()[:n_bytes]).decode("ascii").lower()


def make_id(kind: str, *parts: str) -> str:
    """`<prefix>_<base32(sha256('|'.join(规范化键)))[:16]>`：可复算、无随机量。"""
    if kind not in ID_PREFIX:
        raise ValueError("unknown id kind: %s" % kind)
    key = "|".join(p.strip().lower() for p in parts if p is not None)
    if not key:
        raise ValueError("empty id key for %s" % kind)
    return "%s_%s" % (ID_PREFIX[kind], digest(key, 10)[:16])


def registrable_domain(host: str) -> str:
    """尽力而为的 eTLD+1（用于机构层级比较；不做 DNS）。"""
    host = (host or "").strip().strip(".").lower()
    if not host:
        return ""
    if re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", host):
        return host
    parts = host.split(".")
    if len(parts) <= 2:
        return host
    two = ".".join(parts[-2:])
    if two in MULTI_SUFFIXES:
        return ".".join(parts[-3:])
    return two


def host_of(url: str) -> str:
    try:
        return (urlsplit(url or "").hostname or "").lower()
    except ValueError:
        return ""


def normalize_url(url: str, keep_query: bool = True) -> str:
    """scheme/host 小写、去默认端口与 userinfo、去 fragment、丢跟踪参数、去 index.html。"""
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
    """去重比较用的最终键（http/https 视为同一资源）。"""
    n = normalize_url(url)
    if not n:
        return ""
    parts = urlsplit(n)
    return urlunsplit(("", parts.netloc, parts.path, parts.query, ""))


def slugify(text: str) -> str:
    """通道 slug：NFKC + 小写 + 非 [0-9a-z一-龥] → '-'，60 字符截断。"""
    t = unicodedata.normalize("NFKC", text or "").strip().lower()
    t = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "-", t)
    return t.strip("-")[:60] or "channel"


def normalize_name(text: str) -> str:
    """名称比较键：NFKC + 小写 + 折叠空白 + 去首尾标点。**不做跨语言翻译**。"""
    t = unicodedata.normalize("NFKC", text or "").strip().lower()
    t = re.sub(r"[\s\u3000]+", " ", t)
    t = re.sub(r"^[\W_]+|[\W_]+$", "", t, flags=re.UNICODE)
    return t


def organization_slug(legal_name: str, legal_form_suffixes: Iterable[str] = ()) -> str:
    """机构名 → 机构键 slug：归一化后丢掉结尾的**通用法律形式**（政策来自规则文件）。

    例：`Acme Robotics Inc.` → `acmerobotics`；`世界银行` → `世界银行`。
    返回值不含 `.`，因此不会与"域名键"撞号（见 resolver 的键空间说明）。
    """
    suffixes = frozenset(s.lower() for s in (legal_form_suffixes or ()))
    tokens = [t for t in slugify(legal_name).split("-") if t]
    while tokens and tokens[-1].lower() in suffixes:
        tokens.pop()
    return "".join(tokens)


def host_candidates(url: str) -> list[str]:
    """把 URL 变成候选域名键：完整主机 → eTLD+1 → 去 `www.` 前缀 → 去 `m.`。

    顺序即匹配优先级。为什么要"完整主机"在前：`www.gov.uk` 在某些机构注册表里
    本身就是机构自有主机（单一机构门户），先命中它就**不会**被 `gov.uk` 这个
    多租户平台域接管（否则会把一家机构按平台域拆开，方向二失真）。
    """
    host = host_of(url)
    if not host:
        return []
    out: list[str] = []

    def _add(v: str) -> None:
        if v and v not in out:
            out.append(v)

    _add(host.rstrip("."))
    _add(registrable_domain(host))
    for prefix in ("www.", "m."):
        if host.startswith(prefix) and len(host) > len(prefix):
            _add(host[len(prefix):])
    return out


# ---------------------------------------------------------------------------
# 3. 规则文件加载
# ---------------------------------------------------------------------------


def repo_root() -> Path:
    """仓库根目录（本文件 → identity_service → app → backend → repo）。"""
    return Path(__file__).resolve().parents[3]


def default_rules_path() -> Path:
    env = os.environ.get(ENV_RULES_PATH)
    if env:
        return Path(env)
    return repo_root() / "config" / RULES_FILENAME


class Organization:
    """规则文件里的一条机构条目（人工审定后的注册表行）。"""

    __slots__ = ("organization_id", "display_name", "display_name_local", "canonical_domain",
                 "extra_domains", "parent_organization_id", "names", "aliases", "status",
                 "evidence", "country")

    def __init__(self, raw: dict):
        self.organization_id = str(raw.get("organization_id") or "")
        self.display_name = str(raw.get("display_name") or "")
        self.display_name_local = raw.get("display_name_local") or None
        self.canonical_domain = str(raw.get("canonical_domain") or "").strip().lower()
        self.extra_domains = [str(d).strip().lower() for d in (raw.get("extra_domains") or []) if d]
        self.parent_organization_id = raw.get("parent_organization_id") or None
        self.names = [str(n) for n in (raw.get("names") or []) if n]
        self.aliases = [str(n) for n in (raw.get("aliases") or []) if n]
        self.status = str(raw.get("status") or "confirmed")
        self.evidence = str(raw.get("evidence") or "")
        self.country = raw.get("country") or None

    def to_dict(self) -> dict:
        return {
            "organization_id": self.organization_id,
            "display_name": self.display_name,
            "display_name_local": self.display_name_local,
            "canonical_domain": self.canonical_domain,
            "extra_domains": list(self.extra_domains),
            "parent_organization_id": self.parent_organization_id,
            "names": list(self.names),
            "aliases": list(self.aliases),
            "status": self.status,
            "evidence": self.evidence,
            "country": self.country,
        }


class Rules:
    """一份**不可变**的规则快照：加载后建立索引，解析时零 IO。"""

    def __init__(self, raw: dict, *, path: Path | None = None, sha256: str = ""):
        self.raw = raw
        self.path = path
        self.sha256 = sha256
        self.schema = str(raw.get("schema") or "")
        if self.schema and self.schema != RULES_SCHEMA:
            raise ValueError("规则文件 schema 不匹配：%s ≠ %s" % (self.schema, RULES_SCHEMA))
        self.version = str(raw.get("version") or "")
        if not self.version:
            raise ValueError("规则文件缺少 version 字段（版本化是硬要求）")
        self.generated_at = str(raw.get("generated_at") or "")
        self.notes = str(raw.get("notes") or "")

        self.platform_domains = frozenset(
            str(d).strip().lower() for d in (raw.get("platform_domains") or []) if d)
        self.legal_form_suffixes = frozenset(
            str(s).strip().lower() for s in (raw.get("legal_form_suffixes") or []) if s)
        self.generic_subdomains = frozenset(
            str(s).strip().lower() for s in (raw.get("generic_subdomains") or []) if s)

        self.organizations: dict[str, Organization] = {}
        for row in (raw.get("organizations") or []):
            org = Organization(row)
            if org.organization_id:
                self.organizations[org.organization_id] = org

        # 域名索引：只看"未被多个机构同时声明"的域名（歧义域名一律不进索引）
        domains: dict[str, set[str]] = {}
        for org in self.organizations.values():
            for d in ([org.canonical_domain] if org.canonical_domain else []) + org.extra_domains:
                domains.setdefault(d, set()).add(org.organization_id)
        self.ambiguous_domains = {d: sorted(v) for d, v in domains.items() if len(v) > 1}
        self.domain_index = {d: next(iter(v)) for d, v in domains.items() if len(v) == 1}

        # 名称索引：一级 names（审定名/发布名）→ 机构；二级 aliases（交付文件里的
        # organization_name、跨语言写法）→ 机构。同一键指向多个机构时整键作废并留档。
        def _index(field: str) -> dict[str, str]:
            idx: dict[str, set[str]] = {}
            for org in self.organizations.values():
                for n in getattr(org, field):
                    k = normalize_name(n)
                    if k:
                        idx.setdefault(k, set()).add(org.organization_id)
            return idx

        names_idx = _index("names")
        alias_idx = _index("aliases")
        self.ambiguous_names = {k: sorted(v) for k, v in names_idx.items() if len(v) > 1}
        self.name_index = {k: next(iter(v)) for k, v in names_idx.items() if len(v) == 1}
        self.alias_index: dict[str, str] = {}
        for k, v in alias_idx.items():
            if len(v) == 1 and k not in self.name_index:
                self.alias_index[k] = next(iter(v))
            elif len(v) > 1:
                self.ambiguous_names.setdefault(k, sorted(v))

        # 语言/跨名别名（只有显式声明才合并："国家统计局" ≠ 自动等于英文名）
        self.language_aliases: dict[str, dict] = {}
        for row in (raw.get("name_aliases") or []):
            alias = normalize_name(str(row.get("alias") or ""))
            target = str(row.get("organization_id") or "")
            if not alias or not target:
                continue
            self.language_aliases[alias] = dict(row)

        # 人工裁决绑定（规则无法唯一定位的行；按 publisher_name + domain 精确命中）
        self.bindings = []
        for row in (raw.get("organization_bindings") or []):
            match = dict(row.get("match") or {})
            match["_publisher_name"] = normalize_name(str(match.get("publisher_name") or ""))
            match["_legal_name"] = normalize_name(str(match.get("legal_name") or ""))
            match["_domain"] = str(match.get("domain") or "").strip().lower()
            self.bindings.append({
                "match": match,
                "organization_id": str(row.get("organization_id") or ""),
                "status": str(row.get("status") or "confirmed"),
                "evidence": str(row.get("evidence") or ""),
            })

        self.publisher_roles = dict(raw.get("publisher_roles") or {})
        self.group_rules = dict(raw.get("group_rules") or {})
        self.material_rules = dict(raw.get("material_rules") or {})
        self.review = dict(raw.get("review") or {})

    # -- 便捷查询 ---------------------------------------------------------
    def org(self, organization_id: str) -> Organization | None:
        return self.organizations.get(organization_id or "")

    def is_platform_domain(self, domain_or_host: str) -> bool:
        key = _host_key(domain_or_host)
        if not key:
            return False
        return key in self.platform_domains or registrable_domain(key) in self.platform_domains

    def independent_roles(self) -> frozenset[str]:
        return frozenset(str(r).lower() for r in (
            self.publisher_roles.get("independent") or ["primary"]))

    def non_independent_roles(self) -> frozenset[str]:
        return frozenset(str(r).lower() for r in (
            self.publisher_roles.get("non_independent")
            or ["index", "aggregator", "mirror", "syndication", "republisher", "manual"]))

    def summary(self) -> dict:
        return {
            "version": self.version,
            "schema": self.schema,
            "path": str(self.path) if self.path else None,
            "sha256": self.sha256,
            "organizations": len(self.organizations),
            "platform_domains": len(self.platform_domains),
            "legal_form_suffixes": len(self.legal_form_suffixes),
            "name_aliases": len(self.language_aliases),
            "bindings": len(self.bindings),
            "ambiguous_domains": len(self.ambiguous_domains),
            "ambiguous_names": len(self.ambiguous_names),
        }


def _host_key(host: str) -> str:
    h = (host or "").strip().strip(".").lower()
    for prefix in ("www.", "m."):
        if h.startswith(prefix) and len(h) > len(prefix):
            h = h[len(prefix):]
    return h


_CACHE: dict[str, tuple[float, Rules]] = {}


def load(path: str | Path | None = None) -> Rules:
    """加载规则文件（按路径 + mtime 缓存；改文件即自动重载，测试可注入临时文件）。"""
    p = Path(path) if path else default_rules_path()
    if not p.exists():
        raise RuntimeError(
            "找不到来源身份规则文件：%s（可用环境变量 %s 指定）" % (p, ENV_RULES_PATH))
    mtime = p.stat().st_mtime
    key = str(p.resolve())
    hit = _CACHE.get(key)
    if hit and hit[0] == mtime:
        return hit[1]
    text = p.read_text(encoding="utf-8")
    raw = json.loads(text)
    rules = Rules(raw, path=p, sha256=hashlib.sha256(text.encode("utf-8")).hexdigest())
    _CACHE[key] = (mtime, rules)
    return rules


def clear_cache() -> None:
    _CACHE.clear()


# ---------------------------------------------------------------------------
# 4. 供 `se_v06.registry` 等旧常量名使用的只读视图（保持向后兼容）
# ---------------------------------------------------------------------------


def platform_domains() -> frozenset[str]:
    return load().platform_domains


def legal_form_suffixes() -> frozenset[str]:
    return load().legal_form_suffixes


def describe() -> dict[str, Any]:
    """一行摘要，便于在审计日志/测试里固化"用的是哪一版规则"。"""
    r = load()
    return r.summary()
