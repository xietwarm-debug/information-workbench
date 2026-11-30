"""
ingest_bridge.py —— v0.6 注册表源 → `articles` 的材料落库桥（v0.6.1 集成缺口修复）

为什么需要这个文件（问题陈述）：
  v0.6 的 `registry_runner.execute_source()` 只把适配器结果**数一遍**就返回计数：
  有 `legacy_ep_id` 的源被转发给 `collector_runner.run_one()`（真正写 `articles`），
  而没有 `legacy_ep_id` 的源（**所有新导入的外部源**）采完之后什么都不落库 ——
  条目被解析出来、打印进 outcome，然后消失。治理层（探测/质量/调度）齐备，材料层却是空的。

为什么不在 `registry_runner` 里重写一遍入库逻辑：
  `articles` 的写入契约（C1/C2/C3/C6 见 architecture_v06 §1.2）由 `collector_runner` 定义：
  去重三层语义、`processing_status`、`UserArticleState`、FTS、价值评估的顺序都不能各写一套。
  因此本模块**逐字对齐** `collector_runner.run_one()` 的入库段（dedup/rules/Article/状态/FTS），
  只替换"正文从哪来"（适配器已经给出条目，不再发网络请求）。

与 v0.5 的两个必要差异：
  1. `Article` 的 FK(`pub_id/ch_id/ep_id`) 是裸字符串 + `endpoint.ch_id` 真外键，
     所以纯 v0.6 源必须先有 `publisher/channel/endpoint` 骨架行——
     这就是 `ensure_legacy_triple()`：**确定性 ID、显式标注自动创建、绝不覆盖既有机构行**。
  2. 跨源材料去重靠新表 `material_links`（architecture_v06 §2：材料本体仍是 `articles`，
     不建 `materials_v2`，否则会切断 `quote_verified/char_start/char_end` 对 `clean_content`
     的引用）。本模块每落一条材料就写一条边，供 `events/source_identity.py` 与
     `signals/detector.py` 后面的材料口径使用。
"""
from __future__ import annotations

import json
import logging
import re
import threading
import traceback
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from difflib import SequenceMatcher

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ..collectors.base import CollectedItem
from ..db import session_scope
from ..models import Article, Channel, Endpoint, Publisher, UserArticleState
from ..processing import dedup, extract, rules
from ..processing.text import canonical_url, detect_language
from . import identity
from .fulltext_backfill import (GRADE_FULLTEXT, GRADE_METADATA, GRADE_MISSING,
                                GRADE_RANK, GRADE_STRUCTURED, GRADE_SUMMARY, GRADE_PARTIAL,
                                FULLTEXT_MIN_CHARS, _current_grade, backfill_round, enqueue,
                                ensure_schema, grade_of, host_of, is_fillable)
from .models import MaterialLink, RegistrySource

log = logging.getLogger("iw.registry.ingest")

# ============================================================ 常量
#: 自动创建的骨架行统一打这个标记（`Publisher.source` / `Endpoint.status_reason` 里可见），
#: 目的是让人类一眼分清"治理层自动补的骨架"与"Phase-1 真实机构行"。
AUTO_MARK = "v0.6.1/ingest_bridge"
#: `endpoint.status` 是 Phase-1 事实列（不可被运行时改写），自动行用一个显眼的取值。
AUTO_STATUS = "AUTO_REGISTRY"

#: legacy 骨架 ID 前缀。v0.5 是 `[PEC] + sha1[:10]`（11 字符小写十六进制），
#: 这里用 3 字符小写 ASCII 前缀 + base32，肉眼可辨且**绝不撞号**。
PREFIX_PUBLISHER = "rgp"
PREFIX_CHANNEL = "rgc"
PREFIX_ENDPOINT = "rge"

#: `material_links.link_kind`（architecture_v06 §2 允许的取值）
LINK_EXACT = "exact"          # 该材料的第一条落地记录（is_primary_material=True）
LINK_REPRINT = "reprint"      # 同一材料（键相同）由另一个源/另一条 URL 提供（镜像/通稿转载）
LINK_NEAR_DUP = "near_dup"    # 内容指纹命中既有文章（不同 URL 的同一内容）

_LOCAL_LOCK = threading.RLock()


def _write_lock() -> threading.RLock:
    """复用 `collector_runner.WRITE_LOCK` 串行化写事务。

    为什么必须共用同一把锁：调度器是线程池并发跑源的，SQLite 单库多写会
    "database is locked"；两把不同的锁等于没有锁。取不到（极端情况下的循环导入）
    时退化为本模块私有锁，行为仍是串行。
    """
    try:
        from ..services.collector_runner import WRITE_LOCK
        return WRITE_LOCK
    except Exception:  # noqa: BLE001 —— 锁缺失不该阻断入库
        return _LOCAL_LOCK


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _clean(value, limit: int = 200) -> str | None:
    """把任意值收敛成可入 JSON 的短字符串；空值一律 None（不编造）。"""
    if value is None:
        return None
    text = str(value).strip()
    return text[:limit] or None


# ============================================================ 1. legacy 骨架（Pub/Ch/Ep）
def _stable_id(kind: str, prefix: str, *parts: str) -> str:
    """确定性骨架 ID：`<prefix><base32(sha256(规范化自然键))[:12]>`（15 字符 ≤ String(16)）。

    为什么派生而不是随机：重复调用 / 崩溃重跑 / 两个 worker 同时首采都必须得到**同一行**，
    否则 `articles.ep_id` 会指向一堆同义骨架，`uq_endpoint_url_kind` 也会天天报冲突。
    自然键取"机构域名 / 通道名 / 入口 URL"这些与运行环境无关的量。
    """
    digest = identity.make_id(kind, *parts).split("_", 1)[1]
    return (prefix + digest)[:16]


def _first_lang(src: RegistrySource) -> str | None:
    langs = src.languages if isinstance(src.languages, list) else []
    return _clean(langs[0], 40) if langs else None


# ============================================================ 1b. 机构身份判定（P0-3）
#: 平台型域名：域名是**多租户主机**，同一主机上住着互不相干的机构，
#: 因此"同域名"绝不等于"同机构"，**禁止**作为 publisher 复用键。
#: 与 `research/v0.6/source_engineering/src/se_v06/registry.py::PLATFORM_DOMAINS`
#: 同集合（后端不能 import 研究侧包，所以这里是一份必须同步的镜像；
#: `tests/test_v06_1_ingest_identity.py::test_platform_domains_match_research_side`
#: 在能导入 se_v06 时断言两侧**完全相等**，漂移即失败）。
PLATFORM_DOMAINS = frozenset({
    "github.com", "github.io", "githubusercontent.com", "gitlab.com", "bitbucket.org",
    "readthedocs.io", "pages.dev", "netlify.app", "vercel.app", "sourceforge.net",
    "medium.com", "substack.com", "wordpress.com", "blogspot.com", "notion.site",
    "tumblr.com", "wixsite.com", "webflow.io",
    "zenodo.org", "figshare.com", "osf.io", "arxiv.org", "huggingface.co",
    "openreview.net",
    "youtube.com", "x.com", "twitter.com", "linkedin.com",
    "ec.europa.eu", "europa.eu", "gov.uk", "gov.cn", "gov.br", "go.jp", "gov.au",
    "gc.ca", "gov.in", "gov.sg", "gov.hk", "nasa.gov", "who.int", "worldbank.org",
    "un.org", "wikipedia.org",
})

#: 机构名归一化时丢掉的通用法律形式后缀（不承载区分度）
_LEGAL_FORMS = frozenset({
    "inc", "incorporated", "ltd", "limited", "gmbh", "co", "corp", "corporation",
    "llc", "plc", "ag", "sa", "sas", "bv", "nv", "pty", "oy", "ab", "as", "srl",
    "spa", "kk", "kg", "se", "sl", "sro",
})

#: 机构名"同机构"判定的相似度阈值（归一化字符串的 difflib ratio）
NAME_MATCH_RATIO = 0.88
#: 名称包含关系的**最短**长度：短于它只能是完全相等，否则 "WHO" 之类会吞掉任何含 who 的名字
NAME_CONTAIN_MIN = 8


def is_platform_host(host_or_domain: str) -> bool:
    """该主机是否是多租户平台（判定与机构键规则同源，见 PLATFORM_DOMAINS）。

    只做**精确命中**（先去掉 `www.`/`m.`，再取 registrable domain）：
    `www.gov.uk` → `gov.uk` 命中；`customs.gov.cn`、`ons.gov.uk` 不命中
    （它们是单一机构的门户，若当平台会把一家机构拆成多家）。
    """
    h = (host_or_domain or "").strip().strip(".").lower()
    for prefix in ("www.", "m."):
        if h.startswith(prefix) and len(h) > len(prefix):
            h = h[len(prefix):]
    if not h:
        return False
    return h in PLATFORM_DOMAINS or identity.registrable_domain(h) in PLATFORM_DOMAINS


def name_key(name: str) -> str:
    """机构名 → 归一化键：NFKC + 小写，去标点/折叠空白，去结尾通用法律形式。

    `"Competition and Markets Authority (CMA)"` → `competitionandmarketsauthoritycma`
    `"The World Bank Group"` → `theworldbankgroup`
    """
    t = unicodedata.normalize("NFKC", name or "").lower()
    t = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", " ", t)
    tokens = [x for x in t.split() if x]
    while tokens and tokens[-1] in _LEGAL_FORMS:
        tokens.pop()
    return "".join(tokens)


def names_match(a: str, b: str) -> bool:
    """两个机构名归一化后是否"同一家"。

    三条规则（任一成立即算同一家，全部有长度闸门，宁可新建也不猜）：
      1. 归一化后**完全相等**；
      2. 一方**包含**另一方，且较短一方长度 >= NAME_CONTAIN_MIN（8）——
         "World Bank" ⊂ "The World Bank Group" ✓；"MHRA"(4) ⊄ 长名（走规则 3）；
      3. difflib ratio >= NAME_MATCH_RATIO（0.88）：仅允许个别字符的差异（拼写/缩写变体）。
    """
    ka, kb = name_key(a), name_key(b)
    if not ka or not kb:
        return False
    if ka == kb:
        return True
    short, long_ = (ka, kb) if len(ka) <= len(kb) else (kb, ka)
    if len(short) >= NAME_CONTAIN_MIN and short in long_:
        return True
    return SequenceMatcher(None, ka, kb).ratio() >= NAME_MATCH_RATIO


def publisher_skeleton_id(domain: str, name: str) -> str:
    """publisher 骨架行的确定性 ID（复用键与新建键同一套规则）。

    ★ P0-3：**平台域不进键**。否则 `www.gov.uk` 上两家机构会得到同一个 pub_id
    （v0.6 实测：UK CMA 与 UK MHRA 共用 `pub_id=rgpy5ymwkdmfkypv`，80 条材料全记成 MHRA）。
    """
    key_domain = "" if is_platform_host(domain) else (domain or "")
    return _stable_id("publisher", PREFIX_PUBLISHER, key_domain or name, name)


def _resolve_publisher(session: Session, src: RegistrySource, domain: str) -> Publisher:
    """取（或造）本条源所需的 `publisher` 行。

    复用优先、创建兜底、**绝不改写**已有行。v0.6.1 审计 P0-3 修复后，复用条件是
    **"域名命中 × 机构名相似"两个条件同时成立**，且平台域一律不参与复用：

      ① `legacy_pub_id` 已指向真实行 → 直接用（幂等，回填过的源走这条）；
      ② 域名**非平台域** 且 同域名命中行中**机构名相似**（`names_match`）的只有 1 行 → 复用
         （同一机构多入口共享 publisher，否则 `independent_source_count` 被入口数虚高）；
         同域名但名字不相似 → **不同机构共用同一主机**（gov.uk / github.com 的常态），
         绝不复用，继续往下走（③④）→ 必要时新建；
      ③ 归一化机构名**完全相等**且只命中 1 行 → 复用（同一机构换域名/换入口不重复建行）；
      ④ 都不成立 → 新建一行（`source="v0.6.1/ingest_bridge"` 标记自动创建）。

    为什么 ② 里不再有"同名命中就复用"的旁路：那正是 P0-3 的病灶——只要有 1 行占了域名，
    名字完全不同的机构也会被并进去。名字相似判定见 `names_match`（写死规则，可复算）。
    """
    if src.legacy_pub_id:
        row = session.get(Publisher, src.legacy_pub_id)
        if row is not None:
            return row
    name = _clean(src.publisher_name or src.display_name or domain or src.source_id, 300) or "unknown"

    # ② 域名命中（仅限非平台域）
    if domain and not is_platform_host(domain):
        hits = session.execute(select(Publisher).where(Publisher.domain == domain)).scalars().all()
        same_org = [p for p in hits if names_match(p.name, name)]
        if len(same_org) == 1:
            return same_org[0]

    # ③ 归一化机构名完全相等（跨域名的同一机构）
    key = name_key(name)
    if key:
        hits = session.execute(select(Publisher).where(Publisher.name == name)).scalars().all()
        if len(hits) == 1:
            return hits[0]
        if not hits:                       # 名字写法有细微差异时再按归一化键找一次
            loosely = [p for p in session.execute(select(Publisher)).scalars()
                       if name_key(p.name) == key]
            if len(loosely) == 1:
                return loosely[0]

    # ④ 新建
    pub_id = publisher_skeleton_id(domain, name)
    row = session.get(Publisher, pub_id)
    if row is not None:                       # 并发首采：另一个线程已经造好
        return row
    return create_publisher_row(session, pub_id=pub_id, name=name, domain=domain,
                                country=_clean(src.country, 80), lang=_first_lang(src),
                                registry_source_id=src.source_id, endpoint=src.endpoint)


def create_publisher_row(session: Session, *, pub_id: str, name: str, domain: str,
                         country: str | None, lang: str | None,
                         registry_source_id: str = "", endpoint: str = "") -> Publisher:
    """按自动行契约建一条 publisher 骨架行（**唯一**创建入口）。

    抽成公开函数是为了让数据修正脚本（`research/v0.6.1/fixes/fix_cma_mhra_publisher.py`）
    与运行时走同一段代码：行字段、`source=AUTO_MARK`、`publisher_status=AUTO_STATUS`
    全部一致，修正出来的行和"将来重新采一次会得到的行"逐字段相同（可复算）。
    """
    row = Publisher(
        pub_id=pub_id, name=name, name_local=None, type=None,
        country=country, lang=lang,
        homepage=("https://%s" % domain) if domain else None,
        # 平台域**不写进 publisher.domain**：该列是复用键的输入，写进去等于给下一条
        # 同主机的源埋一颗"按域名命中"的雷（P0-3）。homepage 保留事实，域名为空。
        domain=(None if is_platform_host(domain) else (domain or None)),
        # 溯源：Phase-1 的 `source` 列在这里被借用来标注"自动创建"，便于审计与清理
        source=AUTO_MARK,
        background="由 %s 自动创建：纯 v0.6 源需要 publisher 行承载 articles.pub_id 外键。"
                   "registry_source_id=%s endpoint=%s" % (AUTO_MARK, registry_source_id, endpoint),
        publisher_status=AUTO_STATUS,
        n_channels=0, n_endpoints=0,
    )
    session.add(row)
    session.flush()
    log.info("ingest_bridge: 自动创建 publisher %s (%s)", pub_id, name)
    return row


def _resolve_channel(session: Session, src: RegistrySource, pub: Publisher,
                     domain: str) -> Channel:
    """取（或造）`channel` 行：同机构 + 同入口 URL，或同机构 + 同名称时复用。

    P0-3 复核结论：**本函数不需要再加域名闸门**——它的两个复用条件都以
    `pub_id` 为前缀（`Channel.pub_id == pub.pub_id`），机构身份一旦正确，
    频道就不可能串到别家机构名下。真正会串的是"pub_id 本身错了"，
    而那只发生在 P0-3 修复前的 `_resolve_publisher`（见该函数注释）。
    """
    if src.legacy_ch_id:
        row = session.get(Channel, src.legacy_ch_id)
        if row is not None:
            return row
    name = _clean(src.display_name or pub.name, 400) or "channel"
    url = _clean(src.endpoint, 800)
    if url:
        hits = session.execute(select(Channel).where(Channel.pub_id == pub.pub_id,
                                                     Channel.url == url)).scalars().all()
        if len(hits) == 1:
            return hits[0]
    hits = session.execute(select(Channel).where(Channel.pub_id == pub.pub_id,
                                                 Channel.channel_name == name)).scalars().all()
    if len(hits) == 1:
        return hits[0]

    ch_id = _stable_id("channel", PREFIX_CHANNEL, pub.pub_id, name)
    row = session.get(Channel, ch_id)
    if row is not None:
        return row
    row = Channel(
        ch_id=ch_id, pub_id=pub.pub_id, pub_name=pub.name, channel_name=name,
        content_type=_clean(src.domain_category, 40), url=url,
        lang=_first_lang(src),
        # Channel.tier 是 NOT NULL：未知时用 "U"（未评级），绝不冒充 S/A
        tier=_clean(src.quality_tier, 4) or "U",
        tier_reason="AUTO: 由 %s 自动创建（registry_source_id=%s），tier 继承 registry_sources.quality_tier"
                    % (AUTO_MARK, src.source_id),
        access=_clean(src.access_mode, 20), domain=domain or None,
        status=AUTO_STATUS, n_endpoints=0, n_ok_endpoints=0,
    )
    session.add(row)
    session.flush()
    if (pub.source or "") == AUTO_MARK:       # 只维护自己造的行的计数，绝不动真实机构行
        pub.n_channels = (pub.n_channels or 0) + 1
    log.info("ingest_bridge: 自动创建 channel %s (%s)", ch_id, name)
    return row


def _resolve_endpoint(session: Session, src: RegistrySource, pub: Publisher,
                      ch: Channel, domain: str) -> Endpoint:
    """取（或造）`endpoint` 行：`uq_endpoint_url_kind` 已存在时直接挂上去，不造重复行。"""
    if src.legacy_ep_id:
        row = session.get(Endpoint, src.legacy_ep_id)
        if row is not None:
            return row
    full_kind = (src.endpoint_kind or "html_list").strip().lower()
    # `endpoint.kind` 是 String(10)（Phase-1 契约列），超长 kind 截断，
    # 完整取值落在 adapter_hint/status_reason 里，保证信息不丢。
    kind = full_kind[:10] or "html_list"
    url = _clean(src.endpoint, 1000) or "about:blank"
    row = session.execute(select(Endpoint).where(Endpoint.url == url,
                                                 Endpoint.kind == kind)).scalars().first()
    if row is not None:
        return row
    ep_id = _stable_id("source", PREFIX_ENDPOINT, ch.ch_id, kind, url)
    row = session.get(Endpoint, ep_id)
    if row is not None:
        return row
    row = Endpoint(
        ep_id=ep_id, ch_id=ch.ch_id, pub_id=pub.pub_id, pub_name=pub.name,
        channel_name=ch.channel_name, kind=kind, url=url, domain=domain or None,
        tier=_clean(src.quality_tier, 4), access=_clean(src.access_mode, 20),
        update_freq=str(src.poll_interval_minutes or 360),
        adapter_hint=_clean("%s | endpoint_kind=%s" % (src.adapter or "", full_kind), 300),
        status=AUTO_STATUS,
        status_reason="由 %s 自动创建，仅用于承载 articles.pub_id/ch_id/ep_id 外键。"
                      "registry_source_id=%s endpoint_kind=%s" % (AUTO_MARK, src.source_id, full_kind),
        collection_state="NOT_VERIFIED", consecutive_failures=0,
    )
    session.add(row)
    session.flush()
    if (pub.source or "") == AUTO_MARK:
        pub.n_endpoints = (pub.n_endpoints or 0) + 1
    log.info("ingest_bridge: 自动创建 endpoint %s (kind=%s)", ep_id, full_kind)
    return row


def ensure_legacy_triple(session: Session,
                         registry_source: RegistrySource) -> tuple[str, str, str]:
    """确保本条源有可承载 `Article` 外键的 `(pub_id, ch_id, ep_id)`，并写回 `legacy_ep_id`。

    为什么需要：`Article.pub_id/ch_id/ep_id` 是裸字符串，但 `endpoint.ch_id` 是真外键，
    `articles` 又有 `uq_article_ep_url`；纯 v0.6 源若不先有这三行，任何入库都会
    IntegrityError 或产生"无主文章"（面板里查不到机构/通道）。

    幂等保证：`legacy_ep_id` 已指向存在的 endpoint 且其 channel 也在 → 原样返回；
    否则按确定性 ID 复用/补齐缺失的那几层。**不修改任何既有 publisher/channel 行。**
    """
    src = registry_source
    if src.legacy_ep_id:
        ep = session.get(Endpoint, src.legacy_ep_id)
        if ep is not None and session.get(Channel, ep.ch_id) is not None:
            pub_id = ep.pub_id or src.legacy_pub_id or ""
            # 审计 P1-2：三件套必须**同链**。历史行里出现过 legacy_pub_id/legacy_ch_id
            # 指向 ingest_bridge 自动建的行、而 endpoint 实际挂在 v0.5 既有 publisher 上的情况
            # （如美联储 press_all：ep.pub_id=P5f5846e5fa 而 legacy_pub_id=rgphm…），
            # 于是留下一个 0 文章的孤儿 publisher。这里以 endpoint 为真源就地纠正。
            if src.legacy_pub_id != pub_id or src.legacy_ch_id != ep.ch_id:
                log.info("ingest_bridge: 修正 legacy 三件套 %s (%s/%s → %s/%s)",
                         src.source_id, src.legacy_pub_id, src.legacy_ch_id, pub_id, ep.ch_id)
                src.legacy_pub_id = pub_id
                src.legacy_ch_id = ep.ch_id
                session.flush()
            return (pub_id, ep.ch_id, ep.ep_id)
    domain = identity.registrable_domain(identity.host_of(src.endpoint or ""))
    pub = _resolve_publisher(session, src, domain)
    ch = _resolve_channel(session, src, pub, domain)
    ep = _resolve_endpoint(session, src, pub, ch, domain)
    src.legacy_pub_id = pub.pub_id
    src.legacy_ch_id = ch.ch_id
    src.legacy_ep_id = ep.ep_id
    session.flush()
    return (pub.pub_id, ch.ch_id, ep.ep_id)


# ============================================================ 2. 溯源 / 材料键
def provenance_shell(src: RegistrySource) -> dict:
    """读取可审计的溯源壳。

    `provider` / `provider_record_id` 只从**已有字段**里取（`notes` 的 JSON 壳或
    `adapter_config`），取不到就是 `None`——绝不猜测、绝不用来源名顶替。
    """
    provider = provider_record = None
    notes = (src.notes or "").strip()
    if notes.startswith("{"):
        try:
            obj = json.loads(notes)
        except ValueError:
            obj = None
        if isinstance(obj, dict):
            provider = _clean(obj.get("provider") or obj.get("provider_key"))
            provider_record = _clean(obj.get("provider_record_id") or obj.get("record_id")
                                     or obj.get("provider_id"))
    cfg = src.adapter_config if isinstance(src.adapter_config, dict) else {}
    provider = provider or _clean(cfg.get("provider") or cfg.get("provider_key"))
    provider_record = provider_record or _clean(cfg.get("provider_record_id")
                                               or cfg.get("record_id"))
    return {
        "registry_source_id": src.source_id,
        "provider": provider,
        "provider_record_id": provider_record,
        "adapter": _clean(src.adapter, 40),
        "observed_format": _clean(src.observed_format, 16),
        "endpoint_kind": _clean(src.endpoint_kind, 20),
        "access_mode": _clean(src.access_mode, 16),
        "ingest_bridge": AUTO_MARK,
    }


def material_identity(url: str, title: str | None, body: str | None,
                      canonical: str | None = None) -> tuple[str, str]:
    """返回 `(material_key, material_kind)`，与 `events/source_identity.py::compute_identity()`
    同域（`URL:` / `DOI:` / `ARXIV:` / `REPRINT:` / `TITLE:`）。

    为什么不自己发明一套：`signals/detector.py:464` 与 `events/cluster.py` 已经用
    `articles.source_identity` 作为材料口径；另造一套 ID 会让"同一材料两套键"重现
    A3 §4.5 指出来的独立性高估。计算失败时退化为 `URL:<规范化 URL>`，
    仍保证**跨源同 URL 得到同一个键**（这正是 `material_links` 存在的意义）。
    """
    try:
        from ..events.source_identity import compute_identity
        ident, kind = compute_identity(article_id=0, url=url, title=title, body=body,
                                       canonical_url=canonical, meta=None)
        if ident:
            return ident[:80], (kind or "UNKNOWN")
    except Exception:  # noqa: BLE001 —— 身份计算失败不能阻断入库
        log.debug("ingest_bridge: compute_identity 失败，退化为 URL 键", exc_info=True)
    return ("URL:" + (identity.url_key(canonical or url) or canonical or url))[:80], "URL"


def material_key_for(url: str, title: str | None, body: str | None,
                     canonical: str | None = None) -> str:
    """只要材料键时的便捷包装（`material_links.material_key`）。"""
    return material_identity(url, title, body, canonical)[0]


def _link_material(session: Session, *, article_id: int, material_key: str,
                   source_id: str, link_kind: str | None = None,
                   confidence: float = 1.0) -> bool:
    """写入 `material_links` 边（幂等：`uq_mat_article` 已存在则不重复写）。

    返回 True = 新写了一条边。

    唯一键是 `(material_key, article_id)` —— 表建模的是"材料 ⇄ 文章"，**不是**"材料 ⇄ 来源"，
    因此同一 canonical URL 被第二个源采到时不会多一行（文章本身就是同一行）；
    真正会产生第二条边的是"同一份通稿/镜像，URL 与标题不同"（内容指纹不同 → 新文章，
    材料键相同 → 一条 `reprint` 边）。`is_primary_material` 只给该材料的**第一条**记录。
    """
    key = (material_key or "")[:80]
    if not key:
        return False
    exists = session.execute(
        select(MaterialLink.id).where(MaterialLink.material_key == key,
                                      MaterialLink.article_id == article_id).limit(1)
    ).first()
    if exists:
        return False
    has_primary = session.execute(
        select(MaterialLink.id).where(MaterialLink.material_key == key).limit(1)
    ).first()
    is_primary = not bool(has_primary)
    if link_kind is None:
        link_kind = LINK_EXACT if is_primary else LINK_REPRINT
    session.add(MaterialLink(material_key=key, article_id=article_id, source_id=source_id,
                             link_kind=link_kind, confidence=confidence,
                             is_primary_material=is_primary, created_by="ingest_bridge"))
    session.flush()
    return True


# ============================================================ 3. 正文准备（分级 + 受控详情兜底）
@dataclass
class BodyPlan:
    """一条材料的"正文计划"：分级 + 实际文本 + 是否还需要抓详情。

    v0.6.2（AUD-COL-03）把 v0.6.1 的 `(status, content, html, note)` 元组升级成分级对象：
    摘要不再是终点，而是**兜底**；完整原文优先；调用方据此决定是否入队补全。
    """
    status: str = "failed"        # extraction_status（ok/partial/failed/skipped）
    grade: str = GRADE_METADATA   # 分级（FULLTEXT/PARTIAL/SUMMARY/STRUCTURED/METADATA/MISSING）
    content: str = ""
    raw_html: str | None = None
    note: str | None = None
    method: str | None = None
    summary_text: str = ""        # 官方摘要原文（即便已拿到全文也保留，供 FTS/展示）
    fetched: bool = False         # 本次是否发过详情请求
    fetch_error: str | None = None


def _item_is_structured(item: CollectedItem) -> bool:
    """条目是否是"原始结构化记录"（JSON/SDMX/记录页），而不是散文文章。"""
    raw = item.raw if isinstance(item.raw, dict) else {}
    if raw.get("structured") or raw.get("structured_record"):
        return True
    hint = " ".join(str(raw.get(k) or "") for k in
                    ("observed_format", "record_kind")).lower()
    hint += " " + str(item.content_type_hint or "").lower()
    return any(t in hint for t in ("sdmx", "json_record", "record", "sitemap"))


def _prepare_body(item: CollectedItem, detail_fetcher=None,
                  budget: list | None = None, *, allow_fetch: bool = True) -> BodyPlan:
    """决定一条材料的正文：**完整原文优先 → 细节兜底 → 摘要兜底**。

    v0.6.1 的三处病灶（v0.6.2 修复，逐条对应审计）：
      * COL-01/03：任何非空 `summary` 都无条件 `return`，于是"短摘要 + 可用详情"永远拿不到
        原文（审计反例：18 字摘要、0 次详情请求、预算 1 从未使用）。现在摘要只是候选，
        只要还没拿到 FULLTEXT 且预算可用就**允许**抓详情；
      * 详情抓到的正文不再因"入库分支"被丢弃——分级与文本一起返回，由调用方落库/回填；
      * 分级显式区分 FULLTEXT / PARTIAL / SUMMARY / STRUCTURED / METADATA / MISSING，
        **摘要永远不被标成完整原文**（验收要求）。
    """
    summary_text = item.summary or ""
    candidates: list[BodyPlan] = []

    # ---- L1：feed/API 自带全文（content:encoded / Atom content）----
    if item.content_html and len(item.content_html) > 400:
        ex = extract.from_feed_html(item.content_html, item.title)
        chars = len(ex.content or "")
        if ex.status == "ok" and chars >= FULLTEXT_MIN_CHARS:
            # 已有完整原文 → **不再抓详情页**（零详情请求，COL-01 验收）
            return BodyPlan(status="ok", grade=GRADE_FULLTEXT, content=ex.content or "",
                            raw_html=item.content_html, note=ex.note,
                            method=ex.method or "feed_fulltext", summary_text=summary_text)
        if ex.content:
            candidates.append(BodyPlan(
                status="partial",
                grade=grade_of(extraction_status="partial", chars=chars),
                content=ex.content, raw_html=item.content_html, note=ex.note,
                method=ex.method or "feed_fulltext", summary_text=summary_text))

    # ---- L7：官方摘要（**兜底**，不是终点）----
    if summary_text:
        ex = extract.from_summary_only(summary_text)
        if ex.content:
            candidates.append(BodyPlan(
                status=ex.status, grade=grade_of(extraction_status="partial",
                                                 chars=len(ex.content), from_summary=True),
                content=ex.content, raw_html=None, note=ex.note,
                method=ex.method or "summary_fallback", summary_text=summary_text))

    has_fulltext = any(c.grade == GRADE_FULLTEXT for c in candidates)

    # ---- 详情页兜底（受预算约束；只有还没拿到全文时才花这次请求）----
    if (not has_fulltext) and allow_fetch and detail_fetcher is not None \
            and budget is not None and budget[0] > 0 and item.url:
        budget[0] -= 1
        fetch_error = None
        try:
            html = detail_fetcher(item.url)
        except Exception as exc:  # noqa: BLE001 - 抓详情失败绝不能让整条入库失败
            log.debug("ingest_bridge: 详情兜底失败 %s: %s", item.url[:100], exc)
            html = None
            fetch_error = "%s: %s" % (type(exc).__name__, str(exc)[:150])
        if html:
            ex = extract.from_webpage(item.url, html)
            chars = len(ex.content or "")
            if ex.status == "ok" and chars >= FULLTEXT_MIN_CHARS:
                return BodyPlan(status="ok", grade=GRADE_FULLTEXT, content=ex.content or "",
                                raw_html=html, note=ex.note or "详情页抓取",
                                method=ex.method or "webpage", summary_text=summary_text,
                                fetched=True)
            if ex.content:
                candidates.append(BodyPlan(
                    status="partial",
                    grade=grade_of(extraction_status="partial", chars=chars),
                    content=ex.content, raw_html=html,
                    note=ex.note or "详情页抓取(未达全文质量线)",
                    method=ex.method or "webpage", summary_text=summary_text, fetched=True))
        else:
            fetch_error = fetch_error or "详情页无内容"

    if candidates:
        candidates.sort(key=lambda c: (GRADE_RANK.get(c.grade, 0), len(c.content)),
                        reverse=True)
        best = candidates[0]
        if not best.summary_text:
            best.summary_text = summary_text
        return best

    # ---- 什么都没有：区分"只有结构化记录" / "只有元数据" / "连元数据都没" ----
    structured = _item_is_structured(item)
    grade = GRADE_STRUCTURED if structured else (
        GRADE_METADATA if (item.title or item.published_at) else GRADE_MISSING)
    return BodyPlan(status="failed" if grade != GRADE_STRUCTURED else "partial",
                    grade=grade, content="", raw_html=None,
                    note=("无散文正文，仅原始结构化记录" if structured else "无正文可用"),
                    method="structured_record" if structured else "none",
                    summary_text=summary_text)


# ============================================================ 3b. 受控研究领域（UI-01）
#: `registry_sources.domain_category` 的合法取值（导入侧的受控词表）。
REGISTRY_DOMAIN_CATEGORIES = frozenset({
    "ai_compute", "macro_econ", "gov_policy", "research", "engineering", "health",
    "energy_env", "other", "jobs_demand", "listed_filings", "social_pop",
})
#: 受控**研究领域**词表（`quality/value.py` 的内容推断词表）。域名/主机名一律不属于这里。
try:
    from ..quality.value import DOMAIN_MEDIUM as _DM, DOMAIN_STRONG as _DS
    RESEARCH_DOMAINS = frozenset(_DS) | frozenset(_DM)
except Exception:  # noqa: BLE001
    RESEARCH_DOMAINS = frozenset()
UNKNOWN_DOMAIN = "UNKNOWN"


def controlled_primary_domain(inferred: str | None, domain_category: str | None) -> str:
    """`articles.primary_domain` 的**唯一**写入口径（UI-01）。

    v0.6.1 把 `registrable_domain(url)` 直接写进 `primary_domain`，于是领域菜单里出现
    `carbonbrief.org` / `www.gov.uk` 这类主机名（审计副本实测 57 条）。现在：
      1. 内容推断出的**受控研究领域**优先（`quality.value` 词表，`domain_method='content'`）；
      2. 否则用注册表的受控分类 `domain_category`（必须命中白名单，原样写入）；
      3. 都不成立 → `UNKNOWN`（**绝不**回落成域名）。
    站点主机不丢：写 `articles.source_host` + `source_metadata.source_host`。
    """
    if inferred and inferred in RESEARCH_DOMAINS:
        return inferred
    cat = (domain_category or "").strip()
    if cat in REGISTRY_DOMAIN_CATEGORIES:
        return cat
    return UNKNOWN_DOMAIN


# ============================================================ 4. 单条入库
def _ingest_one(session: Session, src: RegistrySource, prov: dict,
                ids: tuple[str, str, str], item: CollectedItem,
                run_id: str | None, *, detail_fetcher=None,
                fetch_budget: list | None = None) -> dict:
    """落一条 `CollectedItem`。返回 `{"status": "new"|"duplicate"|"skipped", ...}`。

    ★ v0.6.2 关键顺序（AUD-COL-02）：**先去重，再决定要不要花预算抓详情**。
      v0.6.1 是先抓详情再判重，于是固定顺序列表每轮都把预算花在列表最前面那几条旧条目上，
      抓回来的正文落在 duplicate 分支被整段丢弃（审计：3 轮 ×1 次请求，3 条材料仍全空）。
      现在 duplicate 分支**一次请求都不发**：缺正文的材料只入队，由本轮/后轮的公平队列消费预算。
    """
    pub_id, ch_id, ep_id = ids
    url = (item.url or "").strip()
    cu = canonical_url(url)
    if not cu:
        # 没有 URL 就无法做第一层去重，也无法满足 articles.original_url NOT NULL
        return {"status": "skipped", "reason": "无 URL（不可去重，不落库）"}
    domain = identity.registrable_domain(identity.host_of(url)) or None
    site_host = host_of(url) or domain

    # ① 第一层精确去重：canonical URL（跨源也算同一材料 —— 见文件头 §2）
    hit = dedup.find_exact(session, ep_id, url, item.guid, None)
    kind = "url"
    if hit is None:
        chash0 = dedup.compute_hash(item.title or "", item.summary or "")
        hit = session.execute(select(Article).where(Article.content_hash == chash0)
                              .limit(1)).scalars().first()
        kind = "hash"

    if hit is not None:
        return _handle_duplicate(session, src, ids, item, hit, kind, url, cu)

    # ② 新条目：现在才允许花钱（去重之后）
    plan = _prepare_body(item, detail_fetcher, fetch_budget)
    body = plan.content
    body_for_hash = body or item.summary or ""
    chash = dedup.compute_hash(item.title or "", body_for_hash)
    if body:
        # 抓回正文后按**真实内容指纹**再判一次（摘要指纹弱的条目不会因此漏判）
        near_hit = session.execute(select(Article).where(Article.content_hash == chash)
                                   .limit(1)).scalars().first()
        if near_hit is not None:
            return _handle_duplicate(session, src, ids, item, near_hit, "hash", url, cu)
    mkey, mkind = material_identity(url, item.title, body_for_hash, cu)

    meta = dict(item.raw or {}) if isinstance(item.raw, dict) else {}
    meta.update(prov)                       # 溯源字段永远覆盖适配器原始字段
    meta.update({"run_id": _clean(run_id, 64), "material_key": mkey,
                 "material_kind": mkind,
                 "extract_note": plan.note, "extract_method": plan.method,
                 # ★ AUD-COL-03：分级是材料的**显式字段**（摘要不再冒充完整原文）
                 "content_grade": plan.grade,
                 "content_chars": len(plan.content or ""),
                 "content_source": plan.method,
                 "summary_chars": len(plan.summary_text or ""),
                 "detail_fetched": bool(plan.fetched),
                 "thin_content": plan.grade != GRADE_FULLTEXT,
                 # ★ UI-01：站点主机与受控研究领域分开存（primary_domain 不再写域名）
                 "source_host": site_host,
                 "domain_category": _clean(src.domain_category, 24)})
    art = Article(
        pub_id=pub_id, ch_id=ch_id, ep_id=ep_id,
        original_url=url[:1200], canonical_url=cu[:1200],
        original_title=(item.title or "")[:800],
        original_language=item.language or detect_language(item.title),
        # ★ 未知发布时间必须是 NULL：用采集时间顶替会伪造"刚发生"的事实（models.py 头部约束）
        published_at=item.published_at,
        updated_at=item.updated_at,
        discovered_at=_now(), collected_at=_now(),
        content_type=(item.content_type_hint or src.endpoint_kind or "")[:40] or None,
        source_tier=_clean(src.quality_tier, 4),
        # ★ UI-01：primary_domain 只写受控研究领域（内容推断 → 注册表分类 → UNKNOWN），
        #   站点主机写独立列 source_host + source_metadata.source_host。
        primary_domain=controlled_primary_domain(None, src.domain_category),
        source_metadata=meta,
        extraction_status=plan.status,
        clean_content=(plan.content or "")[:200000],
        raw_content=(plan.raw_html or "")[:200000] or None,
        content_hash=chash,
        processing_status="NEW",
        # C1 接线缺口（architecture_v06 §5.3）：入库即写材料身份，避免下游 `AID:` 退化
        source_identity=mkey, source_identity_kind=mkind,
        # 注意：仍记 SUBSCRIPTION —— `signals/detector.py` 把"非 SUBSCRIPTION"当作主动搜索采样，
        # 注册表源属于**定时订阅式**采集，标成别的值会污染采样偏差统计；来源细节在 source_metadata。
        discovery_method="SUBSCRIPTION",
    )
    keep, reason = rules.prefilter(item.title, body, item.summary, url)
    filtered = not keep
    if filtered:
        art.processing_status = "FILTERED"
        art.source_metadata["filtered_reason"] = reason
    session.add(art)
    session.flush()
    # 分级 / 站点主机写独立列（列由 `fulltext_backfill.ensure_schema()` 幂等补齐）
    session.execute(text("UPDATE articles SET content_grade=:g, source_host=:h "
                         "WHERE article_id=:aid"),
                    {"g": plan.grade, "h": site_host, "aid": art.article_id})

    # ② 第二/三层：近似重复（同机构+时间窗）与跨源相关组 —— 只有**有发布时间**时才判，
    #    否则 dedup 的时间窗查询会退化成"跟全库比"，既慢又不可解释。
    if item.published_at is not None:
        near, _score = dedup.find_near_duplicate(session, pub_id, item.title or "",
                                                 item.published_at, body,
                                                 exclude_id=art.article_id)
        if near is not None:
            art.duplicate_of = near.article_id
        group, _aid = dedup.find_related_group(session, item.title or "", item.published_at,
                                               pub_id, exclude_id=art.article_id)
        if group:
            art.relation_group = group
    session.add(UserArticleState(article_id=art.article_id))

    # ③ 价值/时间/语言/领域判定（与 collector_runner 同一路径，纯规则零成本）
    try:
        from ..quality import assess_service as _assess
        pub = session.get(Publisher, pub_id) if pub_id else None
        fields = _assess.assess_one(
            art, publisher_name=(pub.name if pub else None),
            publisher_type=(pub.type if pub else None),
            publisher_score=(pub.score if pub else None),
            # ★ UI-01：领域评估函数**不再收到域名参数**（域名不是研究领域）。
            #   v0.6.1 把 registrable_domain 当 channel_domain 传进去，`infer_domain` 会把它
            #   原样"继承"成 primary_domain，领域菜单因此出现 carbonbrief.org / www.gov.uk。
            publisher_domain=None,
            channel_domain=None, collector="registry",
            relation_group_size=1)
        detail = fields.pop("_value_detail")
        for k, v in fields.items():
            setattr(art, k, v)
        art.source_metadata = dict(art.source_metadata or {}, value_detail=detail)
        session.flush()
    except Exception:  # noqa: BLE001 —— 评估失败绝不能影响入库
        traceback.print_exc()

    # ★ UI-01：无论评估结果如何，primary_domain 一律收敛到"受控研究领域"
    inferred = art.primary_domain if (art.source_metadata or {}).get("domain_method") == "content" \
        else None
    art.primary_domain = controlled_primary_domain(inferred, src.domain_category)
    session.execute(text("UPDATE articles SET primary_domain=:d WHERE article_id=:aid"),
                    {"d": art.primary_domain, "aid": art.article_id})
    if (art.source_metadata or {}).get("domain_method") != "content":
        art.source_metadata = dict(art.source_metadata or {},
                                   domain_method="registry_category"
                                   if art.primary_domain != UNKNOWN_DOMAIN else "unknown",
                                   domain_source="registry_sources.domain_category")

    linked = _link_material(session, article_id=art.article_id, material_key=mkey,
                            source_id=src.source_id)      # 键已存在则自动记为 reprint 边
    # ★ AUD-COL-02/03：正文没到 FULLTEXT 的新材料同样进补全队列（跨轮次公平补全）
    queued = "skipped"
    if is_fillable(plan.grade):
        queued = enqueue(session, article_id=art.article_id, url=url, grade=plan.grade,
                         source_id=src.source_id, reason="新入库材料正文未达全文线")
    return {"status": "new", "article_id": art.article_id, "filtered": filtered,
            "filtered_reason": reason, "material_key": mkey, "linked": linked,
            "grade": plan.grade, "queued": queued, "fetched": plan.fetched,
            "fts": (art.article_id, art.original_title or "", art.title_zh or "",
                    art.summary_zh or (item.summary or "")[:500], art.clean_content or "")}


def _handle_duplicate(session: Session, src: RegistrySource, ids: tuple[str, str, str],
                      item: CollectedItem, hit: Article, kind: str, url: str,
                      cu: str) -> dict:
    """重复条目：**不发任何详情请求**，只补材料边；缺正文就进公平补全队列。

    审计 AUD-COL-02 的反例正是在这里丢东西：v0.6.1 先花预算抓详情，抓回来发现是重复条目
    就整段丢弃（正文落不进库、预算却已花掉）。现在：
      * 去重之后才可能花钱（顺序反过来）；
      * 既有材料已经有完整正文 → 不消耗预算、不入队（验收要求 2）；
      * 既有材料缺正文 → 入队，由 `backfill_round()` 用**公平轮转**消费预算并**版本化回填**。
    """
    pub_id, ch_id, ep_id = ids
    body_for_hash = item.summary or ""
    plan = _prepare_body(item, None, None, allow_fetch=False)
    body_for_hash = plan.content or body_for_hash
    mkey, _mkind = material_identity(url, item.title, body_for_hash, cu)
    link_kind = (LINK_EXACT if getattr(hit, "ep_id", None) == ep_id else LINK_REPRINT) \
        if kind == "url" else LINK_NEAR_DUP
    linked = _link_material(session, article_id=hit.article_id, material_key=mkey,
                            source_id=src.source_id, link_kind=link_kind)
    queued = "skipped"
    hit_grade = _current_grade(hit)
    if is_fillable(hit_grade):          # 既有材料已经有全文 → 不入队、不花预算
        queued = enqueue(session, article_id=hit.article_id, url=url, grade=hit_grade,
                         source_id=src.source_id, reason="重复条目命中但既有材料缺正文")
    return {"status": "duplicate", "kind": kind, "article_id": hit.article_id,
            "linked": linked, "material_key": mkey, "grade": hit_grade,
            "queued": queued, "fetched": False}


# ============================================================ 5. 批量入库
def ingest_items(registry_source_id: str, items: list[CollectedItem],
                 *, run_id: str | None = None, detail_fetcher=None,
                 max_detail_fetches: int = 6) -> dict:
    """把一次适配器采集到的条目落成材料（`articles` + `material_links`）。

    返回计数（`registry_runner` 直接并进 outcome）：
      `items / new_articles / duplicates / filtered / linked / skipped / errors / legacy_ep_id`

    幂等：同一批条目再跑一次 → `new_articles=0`、`duplicates=n`（URL 与内容指纹两条路径都会命中），
    `linked=0`（`material_links` 的唯一键已存在）。这样"重试/重叠 tick"不会制造重复材料。
    """
    stats = {"items": len(items or []), "new_articles": 0, "duplicates": 0, "filtered": 0,
             "linked": 0, "skipped": 0, "errors": 0, "legacy_ep_id": None,
             "source_id": registry_source_id, "run_id": run_id, "material_keys": 0,
             # ---- v0.6.2：内容分级 / 详情请求 / 补全队列计数（Phase D 验收口径）----
             "grade_counts": {}, "fulltext_articles": 0, "summary_only": 0,
             "metadata_only": 0, "detail_fetches": 0, "queued_for_backfill": 0,
             "detail_budget_left": 0, "backfill": None, "backfill_requests": 0}
    if not items:
        return stats
    fts_queue: list[tuple] = []
    touched_ids: list[int] = []
    with _write_lock(), session_scope() as session:
        src = session.get(RegistrySource, registry_source_id)
        if src is None:
            log.warning("ingest_bridge: 来源不存在 %s", registry_source_id)
            stats["error"] = "REGISTRY_SOURCE_NOT_FOUND"
            return stats
        ids = ensure_legacy_triple(session, src)
        stats["legacy_ep_id"] = ids[2]
        ensure_schema(session)          # 补全队列/正文版本表 + articles 新列（幂等）
        prov = provenance_shell(src)
        fetch_budget: list = [max(0, int(max_detail_fetches or 0))]
        keys: set[str] = set()
        for item in items:
            try:
                # 每条一个 SAVEPOINT：单条坏数据不得连坐整批（SQLite 支持嵌套事务）
                with session.begin_nested():
                    res = _ingest_one(session, src, prov, ids, item, run_id,
                                      detail_fetcher=detail_fetcher,
                                      fetch_budget=fetch_budget)
            except Exception as exc:  # noqa: BLE001 —— 坏条目只记账，不炸整轮
                stats["errors"] += 1
                log.warning("ingest_bridge: 条目入库失败 %s: %s", (item.url or "")[:120], exc)
                continue
            status = res.get("status")
            if status == "new":
                stats["new_articles"] += 1
                if res.get("filtered"):
                    stats["filtered"] += 1
                if res.get("fts"):
                    fts_queue.append(res["fts"])
            elif status == "duplicate":
                stats["duplicates"] += 1
            else:
                stats["skipped"] += 1
            if res.get("linked"):
                stats["linked"] += 1
            if res.get("material_key"):
                keys.add(res["material_key"])
            if res.get("grade"):
                g = res["grade"]
                stats["grade_counts"][g] = stats["grade_counts"].get(g, 0) + 1
                if g == GRADE_FULLTEXT:
                    stats["fulltext_articles"] += 1
                elif g == GRADE_SUMMARY:
                    stats["summary_only"] += 1
                elif g in (GRADE_METADATA, GRADE_MISSING):
                    stats["metadata_only"] += 1
            if res.get("fetched"):
                stats["detail_fetches"] += 1
            if res.get("queued") == "inserted":
                stats["queued_for_backfill"] += 1
            if res.get("article_id"):
                touched_ids.append(int(res["article_id"]))
        stats["material_keys"] = len(keys)
        stats["detail_budget_left"] = fetch_budget[0]

    # FTS 在写事务提交之后同步（fts_sync 走原生连接，提前调用会与自己争锁）
    if fts_queue:
        try:
            from ..internal.schema import fts_sync
            for aid, title, title_zh, summary, content in fts_queue:
                fts_sync(aid, title, title_zh, summary, content)
        except Exception:  # noqa: BLE001 —— FTS 失败不回滚已入库的材料
            traceback.print_exc()

    # ★ AUD-COL-02：本批没用完的详情预算交给**公平补全队列**（而不是留在列表顺序上）。
    #   队列跨轮次持久化：固定顺序的旧条目第二轮起不会再抢到预算，缺正文的旧材料轮转补全。
    if detail_fetcher is not None and fetch_budget[0] > 0:
        try:
            stats["backfill"] = backfill_round(
                detail_fetcher, fetch_budget[0],
                article_ids=sorted(set(touched_ids)) or None)
            stats["backfill_requests"] = stats["backfill"].get("fetched", 0)
        except Exception:  # noqa: BLE001 —— 补全失败绝不影响本次入库结果
            log.warning("ingest_bridge: 补全队列本轮失败", exc_info=True)

    log.info("ingest_bridge: %s → items=%d new=%d dup=%d filtered=%d links=%d "
             "fulltext=%d queued=%d backfill=%s", registry_source_id, stats["items"],
             stats["new_articles"], stats["duplicates"], stats["filtered"],
             stats["linked"], stats["fulltext_articles"], stats["queued_for_backfill"],
             stats.get("backfill_requests"))
    return stats
