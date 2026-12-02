"""
api_adapters.py —— API 采集适配器（适配器模式）

每个适配器声明：
  build_request()  → URL + 参数（含时间范围 / 分页 / 主题约束）
  parse()          → 统一 CollectedItem 列表 + 下一页游标
  rate_limit       → 每次请求的最小间隔秒数
  auth             → 是否需要 key（本文件里 4 个都不需要，便于本地零配置运行）

已实现并实测通过（2026-11-27，见 evidence/collection_logs/）：
  arxiv          —— arXiv Atom API（原子物理/CS/AI 等，支持分类 + 关键词 + 时间窗）
  datacite       —— DataCite REST API（数据集/DOI 元数据；**必须带 query 与 page[size] 约束**）
  zenodo         —— Zenodo Records API（开放科研产出；同样必须带 q 与 size）
  clinicaltrials —— ClinicalTrials.gov v2（临床试验注册更新，生命科学监测用）

设计约束（任务书 §9）：
- 绝不对大型数据库无条件全量抓取：每个适配器都有 max_items 上限与主题/时间过滤；
- 增量：用 "since" 时间窗 + 游标推进，而不是从第 1 页爬到第 N 页；
- API 返回 200 但 0 条记录，属于 EMPTY 而不是失败。
"""
from __future__ import annotations

import json
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import feedparser

from ..processing.text import clean_html_text, detect_language
from .base import CollectedItem, Collector, CollectorResult
from .http import FetchError, fetcher

ATOM = "{http://www.w3.org/2005/Atom}"


def _iso(dt: datetime | None) -> str | None:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if dt else None


def _parse_dt(s: str | None) -> datetime | None:
    if not s:
        return None
    s = s.strip().replace("Z", "+00:00")
    for fmt in (None, "%Y-%m-%d", "%Y-%m"):
        try:
            dt = datetime.fromisoformat(s) if fmt is None else datetime.strptime(s, fmt)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def _s(v) -> str:
    """HAL/其他 API 常把单值字段返回成 list，这里统一成字符串"""
    if v is None:
        return ""
    if isinstance(v, (list, tuple)):
        return str(v[0]) if v else ""
    return str(v)


class BaseApiAdapter(Collector):
    name = "api"
    adapter_key = "base"
    rate_limit_sec = 1.0
    requires_key = False
    default_config: dict = {}

    def config(self, cfg: dict | None) -> dict:
        out = dict(self.default_config)
        out.update({k: v for k, v in (cfg or {}).items() if v is not None})
        return out

    def build_url(self, cfg: dict, cursor: str | None) -> str:
        raise NotImplementedError

    def parse(self, payload: bytes, cfg: dict) -> tuple[list[CollectedItem], str | None]:
        raise NotImplementedError

    def collect(self, *, url: str, config: dict | None = None, etag: str | None = None,
                last_modified: str | None = None, cursor: str | None = None) -> CollectorResult:
        cfg = self.config(config)
        if self.requires_key and not cfg.get("key"):
            return CollectorResult(ok=False, error_type="AUTH",
                                   error_message="该 API 需要访问密钥，未配置")
        req_url = self.build_url(cfg, cursor)
        # 把游标以内部键传给 parse（各适配器的游标语义不同：页号 / 起始偏移 / token）
        cfg["_cursor"] = cursor
        cfg["_page"] = int(cursor) if str(cursor or "").isdigit() else 1
        cfg["_start"] = int(cursor) if str(cursor or "").isdigit() else 0
        time.sleep(self.rate_limit_sec)
        try:
            res = fetcher().get(req_url)
        except FetchError as e:
            return CollectorResult(ok=False, error_type=e.error_type, error_message=e.message,
                                   http_status=e.http_status)
        if res.status >= 400:
            return CollectorResult(ok=False, error_type="HTTP",
                                   error_message="HTTP %s %s" % (res.status, req_url[:120]),
                                   http_status=res.status)
        try:
            items, next_cursor = self.parse(res.content, cfg)
        except ET.ParseError as e:
            return CollectorResult(ok=False, error_type="PARSE",
                                   error_message="XML 解析失败：%s" % e, http_status=res.status)
        except json.JSONDecodeError as e:
            return CollectorResult(ok=False, error_type="PARSE",
                                   error_message="JSON 解析失败：%s" % e, http_status=res.status)
        except (KeyError, TypeError, ValueError) as e:
            return CollectorResult(ok=False, error_type="PARSE",
                                   error_message="字段结构不符预期：%s" % e, http_status=res.status)
        if not items:
            return CollectorResult(ok=True, items=[], http_status=res.status, cursor=next_cursor,
                                   note="接口返回 0 条记录（可能时间窗内无新数据）")
        return CollectorResult(ok=True, items=items, http_status=res.status, cursor=next_cursor)


# ------------------------------------------------------------------ arXiv
class ArxivAdapter(BaseApiAdapter):
    adapter_key = "arxiv"
    rate_limit_sec = 3.0            # arXiv 要求礼貌间隔
    default_config = {
        "categories": ["cs.AI"],     # 可多个；空表示用 search_query 全局
        "keywords": [],              # 关键词（AND）
        "days": 3,                   # 时间窗
        "max_items": 20,
        "sort": "submittedDate",
    }

    def build_url(self, cfg: dict, cursor: str | None) -> str:
        parts = []
        cats = cfg.get("categories") or []
        if cats:
            parts.append("(" + " OR ".join("cat:%s" % c for c in cats) + ")")
        for kw in (cfg.get("keywords") or []):
            parts.append('all:"%s"' % kw)
        days = int(cfg.get("days") or 3)
        since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y%m%d%H%M")
        parts.append("submittedDate:[%s TO %s]" % (
            since, datetime.now(timezone.utc).strftime("%Y%m%d%H%M")))
        q = " AND ".join(parts) if parts else "all:*"
        params = {"search_query": q, "start": cursor or "0",
                  "max_results": str(int(cfg.get("max_items") or 20)),
                  "sortBy": cfg.get("sort") or "submittedDate", "sortOrder": "descending"}
        return "http://export.arxiv.org/api/query?" + urlencode(params)

    def parse(self, payload: bytes, cfg: dict) -> tuple[list[CollectedItem], str | None]:
        feed = feedparser.parse(payload)
        items = []
        for e in feed.entries:
            link = e.get("link") or ""
            title = clean_html_text(e.get("title") or "")
            if not link or not title:
                continue
            cats = [t.get("term") for t in (e.get("tags") or []) if t.get("term")]
            items.append(CollectedItem(
                url=link, title=title,
                summary=clean_html_text(e.get("summary") or "")[:1200],
                published_at=_parse_dt(e.get("published")) or _parse_dt(e.get("updated")),
                updated_at=_parse_dt(e.get("updated")),
                guid=e.get("id"), language="en",
                author=", ".join(a.get("name") for a in (e.get("authors") or [])[:5]) or None,
                tags=cats[:8], content_type_hint="研究成果",
                raw={"arxiv_id": (e.get("id") or "").rsplit("/", 1)[-1], "categories": cats},
            ))
        start = int((cfg.get("_start") or 0))
        next_cursor = str(start + len(items)) if len(items) >= int(cfg.get("max_items") or 20) else None
        return items, next_cursor


# ------------------------------------------------------------------ DataCite
class DataCiteAdapter(BaseApiAdapter):
    adapter_key = "datacite"
    rate_limit_sec = 1.0
    default_config = {
        "query": 'types.resourceTypeGeneral:"Dataset"',
        "days": 7,
        "max_items": 20,
        "client_id": None,
    }

    def build_url(self, cfg: dict, cursor: str | None) -> str:
        days = int(cfg.get("days") or 7)
        since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
        q = cfg.get("query") or "*"
        q = "%s AND created:[%s TO *]" % (q, since)
        page = int(cursor or 1)
        params = {"query": q, "page[size]": str(int(cfg.get("max_items") or 20)),
                  "page[number]": str(page), "sort": "-created"}
        if cfg.get("client_id"):
            params["client-id"] = cfg["client_id"]
        return "https://api.datacite.org/dois?" + urlencode(params)

    def parse(self, payload: bytes, cfg: dict) -> tuple[list[CollectedItem], str | None]:
        data = json.loads(payload)
        items = []
        for d in data.get("data") or []:
            a = d.get("attributes") or {}
            titles = a.get("titles") or []
            title = clean_html_text(titles[0].get("title") if titles else "") or (a.get("doi") or "")
            if not title:
                continue
            descs = a.get("descriptions") or []
            summary = ""
            for de in descs:
                if de.get("descriptionType") in (None, "Abstract"):
                    summary = clean_html_text(de.get("description") or "")
                    break
            url = a.get("url") or ("https://doi.org/%s" % a.get("doi"))
            items.append(CollectedItem(
                url=url, title=title, summary=summary[:1200],
                published_at=_parse_dt(a.get("published")) or _parse_dt(a.get("created")),
                updated_at=_parse_dt(a.get("updated")), guid=a.get("doi"),
                language=(a.get("language") or detect_language(title)),
                author=(a.get("creators") or [{}])[0].get("name") if a.get("creators") else None,
                tags=[s.get("subject") for s in (a.get("subjects") or []) if s.get("subject")][:8],
                content_type_hint="数据统计",
                raw={"doi": a.get("doi"), "publisher": a.get("publisher"),
                     "resource_type": (a.get("types") or {}).get("resourceTypeGeneral")},
            ))
        meta = data.get("meta") or {}
        total_pages = meta.get("totalPages") or 1
        page = int(cfg.get("_page") or 1)
        next_cursor = str(page + 1) if page < int(total_pages) else None
        return items, next_cursor


# ------------------------------------------------------------------ Zenodo
class ZenodoAdapter(BaseApiAdapter):
    adapter_key = "zenodo"
    rate_limit_sec = 1.0
    default_config = {
        "query": "type:(dataset OR publication)",
        "days": 7,
        "max_items": 20,
        "communities": [],
    }

    def build_url(self, cfg: dict, cursor: str | None) -> str:
        days = int(cfg.get("days") or 7)
        since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
        q = "%s AND created:[%s TO *]" % (cfg.get("query") or "*", since)
        page = int(cursor or 1)
        params = {"q": q, "size": str(int(cfg.get("max_items") or 20)), "page": str(page),
                  "sort": "mostrecent"}
        if cfg.get("communities"):
            params["communities"] = ",".join(cfg["communities"])
        return "https://zenodo.org/api/records?" + urlencode(params)

    def parse(self, payload: bytes, cfg: dict) -> tuple[list[CollectedItem], str | None]:
        data = json.loads(payload)
        hits = (data.get("hits") or {})
        items = []
        for h in hits.get("hits") or []:
            m = h.get("metadata") or {}
            title = clean_html_text(m.get("title") or "")
            if not title:
                continue
            url = (h.get("links") or {}).get("self_html") or \
                  (h.get("links") or {}).get("html") or ("https://zenodo.org/record/%s" % h.get("id"))
            items.append(CollectedItem(
                url=url, title=title,
                summary=clean_html_text(m.get("description") or "")[:1200],
                published_at=_parse_dt(m.get("publication_date")) or _parse_dt(h.get("created")),
                updated_at=_parse_dt(h.get("updated")), guid=str(h.get("id")),
                language=detect_language(title), author=(m.get("creators") or [{}])[0].get("name"),
                tags=[k if isinstance(k, str) else k.get("title") for k in
                      (m.get("keywords") or [])][:8],
                content_type_hint="研究成果",
                raw={"zenodo_id": h.get("id"), "doi": m.get("doi"),
                     "zenodo_files": [f["key"] for f in h.get("files") or []
                                      if isinstance(f, dict) and isinstance(f.get("key"), str)],
                     "resource_type": (m.get("resource_type") or {}).get("title")},
            ))
        total = int(hits.get("total") or 0)
        page = int(cfg.get("_page") or 1)
        size = int(cfg.get("max_items") or 20)
        next_cursor = str(page + 1) if page * size < total else None
        return items, next_cursor


# ------------------------------------------------------------------ ClinicalTrials.gov v2
class ClinicalTrialsAdapter(BaseApiAdapter):
    adapter_key = "clinicaltrials"
    rate_limit_sec = 1.0
    default_config = {
        "query": "",              # 例如 "semaglutide" / "CAR-T"
        "status": ["RECRUITING", "ACTIVE_NOT_RECRUITING"],
        "days": 14,
        "max_items": 20,
    }

    def build_url(self, cfg: dict, cursor: str | None) -> str:
        days = int(cfg.get("days") or 14)
        since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
        params = {
            "format": "json",
            "pageSize": str(int(cfg.get("max_items") or 20)),
            "sort": "LastUpdatePostDate:desc",
            "filter.advanced": "AREA[LastUpdatePostDate]RANGE[%s,MAX]" % since,
        }
        if cursor:
            params["pageToken"] = cursor          # 空 pageToken 会被接口判为 400
        if cfg.get("query"):
            params["query.term"] = cfg["query"]
        if cfg.get("status"):
            params["filter.overallStatus"] = ",".join(cfg["status"])
        return "https://clinicaltrials.gov/api/v2/studies?" + urlencode(params)

    def parse(self, payload: bytes, cfg: dict) -> tuple[list[CollectedItem], str | None]:
        data = json.loads(payload)
        items = []
        for st in data.get("studies") or []:
            ps = st.get("protocolSection") or {}
            ident = ps.get("identificationModule") or {}
            status = ps.get("statusModule") or {}
            desc = ps.get("descriptionModule") or {}
            sponsor = (ps.get("sponsorCollaboratorsModule") or {}).get("leadSponsor") or {}
            nct = ident.get("nctId")
            if not nct:
                continue
            conds = (ps.get("conditionsModule") or {}).get("conditions") or []
            items.append(CollectedItem(
                url="https://clinicaltrials.gov/study/%s" % nct,
                title=clean_html_text(ident.get("briefTitle") or nct),
                summary=clean_html_text(desc.get("briefSummary") or "")[:1200],
                published_at=_parse_dt(status.get("studyFirstPostDateStruct", {}).get("date")),
                updated_at=_parse_dt(status.get("lastUpdatePostDateStruct", {}).get("date")),
                guid=nct, language="en", author=sponsor.get("name"),
                tags=conds[:8], content_type_hint="研究成果",
                raw={"nct_id": nct, "overall_status": status.get("overallStatus"),
                     "phase": (ps.get("designModule") or {}).get("phases")},
            ))
        return items, (data.get("nextPageToken") or None)


ADAPTERS: dict[str, BaseApiAdapter] = {
    "arxiv": ArxivAdapter(),
    "datacite": DataCiteAdapter(),
    "zenodo": ZenodoAdapter(),
    "clinicaltrials": ClinicalTrialsAdapter(),
}


def get_adapter(key: str | None) -> BaseApiAdapter | None:
    return ADAPTERS.get((key or "").strip().lower())


# ------------------------------------------------------------------ HAL（法国开放档案）
class HALAdapter(BaseApiAdapter):
    adapter_key = "hal"
    rate_limit_sec = 1.0
    default_config = {"query": "*:*", "days": 7, "max_items": 20, "domain": None}

    def build_url(self, cfg: dict, cursor: str | None) -> str:
        days = int(cfg.get("days") or 7)
        since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        q = "%s AND submittedDate_tdate:[%s TO *]" % (cfg.get("query") or "*:*", since)
        if cfg.get("domain"):
            q += ' AND domain_s:"%s"' % cfg["domain"]
        params = {"q": q, "rows": str(int(cfg.get("max_items") or 20)),
                  "start": str(int(cursor or 0)),
                  "sort": "submittedDate_tdate desc",
                  "fl": "docid_s,title_s,abstract_s,uri_s,publicationDate_s,submittedDate_s,"
                        "authFullName_s,language_s,keyword_s,docType_s"}
        return "https://api.archives-ouvertes.fr/search/?" + urlencode(params)

    def parse(self, payload: bytes, cfg: dict) -> tuple[list[CollectedItem], str | None]:
        data = json.loads(payload)
        docs = ((data.get("response") or {}).get("docs")) or []
        items = []
        for d in docs:
            title = clean_html_text(_s(d.get("title_s")))
            if not title:
                continue
            url = _s(d.get("uri_s")) or ("https://hal.science/hal-%s" % _s(d.get("docid_s")))
            items.append(CollectedItem(
                url=url, title=title,
                summary=clean_html_text(_s(d.get("abstract_s")))[:1200],
                published_at=_parse_dt(_s(d.get("publicationDate_s")) or
                                       _s(d.get("submittedDate_s"))),
                updated_at=_parse_dt(_s(d.get("submittedDate_s"))),
                guid=_s(d.get("docid_s")),
                language=(_s(d.get("language_s")) or "fr")[:2],
                author=_s(d.get("authFullName_s")) or None,
                tags=[_s(k) for k in (d.get("keyword_s") or [])][:8],
                content_type_hint="研究成果",
                raw={"hal_id": _s(d.get("docid_s")), "doc_type": _s(d.get("docType_s"))},
            ))
        total = int((data.get("response") or {}).get("numFound") or 0)
        start = int(cfg.get("_start") or 0)
        next_cursor = str(start + len(items)) if start + len(items) < total else None
        return items, next_cursor


# ------------------------------------------------------------------ bioRxiv / medRxiv
class BiorxivAdapter(BaseApiAdapter):
    """bioRxiv / medRxiv 预印本（/details 接口，含摘要与分类；新预印本监测用）"""
    adapter_key = "biorxiv"
    rate_limit_sec = 1.0
    default_config = {"server": "biorxiv", "days": 3, "max_items": 30}

    def build_url(self, cfg: dict, cursor: str | None) -> str:
        server = cfg.get("server") or "biorxiv"
        days = int(cfg.get("days") or 3)
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=days)
        # /details/{server}/{from}/{to}/{cursor} 返回区间内的预印本（每页 100 条上限）
        return "https://api.biorxiv.org/details/%s/%s/%s/%s" % (
            server, start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d"), cursor or "0")

    def parse(self, payload: bytes, cfg: dict) -> tuple[list[CollectedItem], str | None]:
        data = json.loads(payload)
        coll = data.get("collection") or []
        server = cfg.get("server") or "biorxiv"
        items = []
        for d in coll[:int(cfg.get("max_items") or 30)]:
            doi = d.get("doi")
            title = clean_html_text(d.get("title") or "")
            if not doi or not title:
                continue
            items.append(CollectedItem(
                url="https://www.%s.org/content/%s" % (server, doi),
                title=title,
                summary=clean_html_text(d.get("abstract") or "")[:1200],
                published_at=_parse_dt(d.get("date")),
                guid=doi, language="en",
                author=(d.get("authors") or "").split(";")[0].strip() or None,
                tags=[d.get("category")] if d.get("category") else [],
                content_type_hint="研究成果",
                raw={"doi": doi, "server": server, "category": d.get("category"),
                     "type": d.get("type"), "version": d.get("version")},
            ))
        msgs = (data.get("messages") or [{}])[0]
        try:
            total = int(str(msgs.get("total") or 0).replace(",", ""))
        except ValueError:
            total = 0
        start = int(cfg.get("_start") or 0)
        next_cursor = str(start + len(coll)) if coll and start + len(coll) < total else None
        return items, next_cursor


ADAPTERS["hal"] = HALAdapter()
ADAPTERS["biorxiv"] = BiorxivAdapter()

API_HOST_MAP = {
    "api.datacite.org": "datacite",
    "zenodo.org/api": "zenodo",
    "export.arxiv.org": "arxiv",
    "clinicaltrials.gov": "clinicaltrials",
    "api.archives-ouvertes.fr": "hal",
    "api.biorxiv.org": "biorxiv",
    "api.medrxiv.org": "biorxiv",
}


def adapter_for_url(url: str, adapter_key: str | None = None) -> BaseApiAdapter | None:
    if adapter_key:
        ad = get_adapter(adapter_key)
        if ad:
            return ad
    u = (url or "").lower()
    for host, key in API_HOST_MAP.items():
        if host in u:
            return ADAPTERS.get(key)
    return None
