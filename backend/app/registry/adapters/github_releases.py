"""
adapters/github_releases.py —— GitHub Releases 适配器（releases.atom 优先，REST 兜底）

为什么值得单独一个适配器：Gemini 交付表里 6 个源的 `collection_methods` 是 `ATOM + REST_API`，
`content_types=releases`，入口一律是 `https://github.com/{owner}/{repo}/releases`。
这类源用通用 `feed` 适配器能跑，但会丢掉发布语义：**tag、是否预发布、发布说明正文**——
而"哪个版本上了什么"正是这类源的全部价值。

两条通道（按可靠性排序，不并发）：
  1. `https://github.com/{owner}/{repo}/releases.atom` —— 公开、无配额、无需凭据；
  2. `https://api.github.com/repos/{owner}/{repo}/releases` —— 兜底，未认证 60 次/小时/IP。

诚实边界（实测记录，不得写成"稳定可用"）：
  * 截至 v0.6.1 取样本时，本机出口到 `github.com` **连接超时**（ConnectTimeout），
    `api.github.com` 正常——所以 `atom` 通道的解析只用离线夹具验证，
    `rest` 通道用真实响应验证（`research/v0.6.1/adapter_samples/github_flask_releases_rest.json`）。
  * `releases.atom` **不含** `prerelease` 字段：此时 `prerelease` 记 `None` 且
    `prerelease_known=False`，绝不用标题里的 `-rc`/`beta` 去猜。
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

from ...collectors.base import CollectedItem
from ...processing.text import clean_html_text
from .base import (Adapter, AdapterContext, AdapterResult, ErrorType, detect_encoding_or_text,
                   fetch_once, not_modified_result)

ATOM_URL = "https://github.com/{repo}/releases.atom"
REST_URL = "https://api.github.com/repos/{repo}/releases?per_page={n}"
REPO_IN_PATH = re.compile(r"^/([^/]+)/([^/]+?)(?:/releases(?:/tag/[^/]+)?)?/?$")
BODY_SUMMARY_CHARS = 600


def parse_repo(url: str, *, declared: str | None = None) -> str | None:
    """从任意 GitHub URL（网页/API）提取 `owner/repo`；`config.repo` 优先。"""
    if declared:
        text = str(declared).strip().strip("/")
        return text if re.match(r"^[\w.-]+/[\w.-]+$", text) else None
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    path = parts.path or ""
    if host in ("github.com", "www.github.com"):
        m = REPO_IN_PATH.match(path)
        return "%s/%s" % (m.group(1), m.group(2)) if m else None
    if host == "api.github.com":
        m = re.match(r"^/repos/([^/]+)/([^/]+)", path)
        return "%s/%s" % (m.group(1), m.group(2)) if m else None
    if host.endswith("githubusercontent.com"):
        m = REPO_IN_PATH.match(path)
        return "%s/%s" % (m.group(1), m.group(2)) if m else None
    return None


def _dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def parse_releases_atom(data: bytes, *, repo: str = "") -> dict:
    """
    解析 `releases.atom`。

    GitHub 的 releases atom 每条 entry：`<title>`（tag 或 release 名）、`<link href=.../tag/x>`、
    `<updated>`、`<id>tag:github.com,2008:Repository/<id>/<tag></id>`、`<content>`（发布说明 HTML）。
    """
    import feedparser

    feed = feedparser.parse(data)
    entries = list(getattr(feed, "entries", []) or [])
    out = {"ok": bool(entries), "repo": repo, "feed_title": (feed.feed or {}).get("title"),
           "entry_count": len(entries), "releases": [], "bozo": bool(getattr(feed, "bozo", False)),
           "parse_error": None if entries else "no entries parsed"}
    for e in entries:
        link = (e.get("link") or "").strip()
        if not link:
            for cand in (e.get("links") or []):
                if cand.get("href"):
                    link = cand["href"].strip()
                    break
        title = clean_html_text(e.get("title") or "").strip()
        tag = _tag_from(title=title, link=link, entry_id=e.get("id") or "")
        body_raw = ""
        for part in (e.get("content") or []):
            if isinstance(part, dict) and part.get("value"):
                body_raw = part["value"]
                break
        if not body_raw:
            body_raw = e.get("summary") or ""
        body = clean_html_text(body_raw)
        published = e.get("published") or e.get("updated")
        out["releases"].append({
            "tag": tag, "name": title, "url": link,
            "published_at": published,
            "published_at_iso": (_dt(published).isoformat() if _dt(published) else None),
            "prerelease": None, "prerelease_known": False, "draft": None,
            "body_chars": len(body), "body_summary": body[:BODY_SUMMARY_CHARS],
            "entry_id": (e.get("id") or "")[:200] or None,
        })
    return out


def _tag_from(*, title: str, link: str, entry_id: str) -> str | None:
    m = re.search(r"/tag/([^\s/]+)", link or "")
    if m:
        return m.group(1)
    m = re.search(r"/tag/([^\s]+)$", entry_id or "")
    if m:
        return m.group(1).replace("tag:", "").strip()
    return title or None


def parse_releases_rest(doc: Any, *, repo: str = "") -> dict:
    """解析 REST `/repos/{o}/{r}/releases` 的 JSON 数组。"""
    rows = doc if isinstance(doc, list) else (doc.get("items") if isinstance(doc, dict) else None)
    if not isinstance(rows, list):
        err = ""
        if isinstance(doc, dict) and doc.get("message"):
            err = str(doc["message"])[:200]
        return {"ok": False, "repo": repo, "entry_count": 0, "releases": [],
                "parse_error": "响应不是 release 数组%s" % (("：" + err) if err else "")}
    out = {"ok": bool(rows), "repo": repo, "entry_count": len(rows), "releases": [],
           "parse_error": None if rows else "empty release list"}
    for r in rows:
        if not isinstance(r, dict):
            continue
        body = clean_html_text(r.get("body") or "")
        out["releases"].append({
            "tag": r.get("tag_name") or None,
            "name": r.get("name") or r.get("tag_name") or "",
            "url": r.get("html_url") or "",
            "published_at": r.get("published_at") or r.get("created_at"),
            "published_at_iso": (_dt(r.get("published_at") or r.get("created_at")).isoformat()
                                 if _dt(r.get("published_at") or r.get("created_at")) else None),
            "prerelease": bool(r.get("prerelease")) if "prerelease" in r else None,
            "prerelease_known": "prerelease" in r,
            "draft": bool(r.get("draft")) if "draft" in r else None,
            "body_chars": len(body), "body_summary": body[:BODY_SUMMARY_CHARS],
            "assets_count": len(r.get("assets") or []),
            "release_id": r.get("id"),
        })
    return out


class GithubReleasesAdapter(Adapter):
    """
    GitHub releases：一次请求取 atom；atom 不可用时用**同一次探测预算内的第 2 次请求**取 REST。

    配置：`{"repo": "pallets/flask", "prefer": "atom|rest", "max_items": 30}`
    """
    kind = "github_releases"
    adapter_name = "github_releases"
    degradation_path = "github_releases_to_atom"
    default_config = {"repo": None, "prefer": "atom", "max_items": 30}

    def validate_config(self, config: dict) -> list[str]:
        cfg = config or {}
        repo = cfg.get("repo")
        if repo and not re.match(r"^[\w.-]+/[\w.-]+$", str(repo)):
            return ["repo 必须是 owner/name 形式"]
        if str(cfg.get("prefer") or "atom").lower() not in ("atom", "rest"):
            return ["prefer 只支持 atom|rest"]
        return []

    def probe(self, ctx: AdapterContext) -> AdapterResult:
        return self._run(ctx)

    def collect(self, ctx: AdapterContext) -> AdapterResult:
        return self._run(ctx)

    # ------------------------------------------------------------------ 内部
    def _run(self, ctx: AdapterContext) -> AdapterResult:
        cfg = {**self.default_config, **{k: v for k, v in (ctx.config or {}).items()
                                         if v is not None}}
        repo = parse_repo(ctx.endpoint_url, declared=cfg.get("repo"))
        if not repo:
            res = AdapterResult(ok=False, error_type=ErrorType.CONFIG.value,
                                reason_code="REPO_NOT_RESOLVED",
                                error_message="无法从入口 URL 解析 owner/repo（请在 adapter_config.repo 声明）",
                                levels={"sample_obtained": False, "sample_parsed": False})
            res.add_issue("CONFIG_ERROR", severity="error", field_="endpoint",
                          message=res.error_message)
            return res

        prefer = str(cfg.get("prefer") or "atom").lower()
        is_api_host = (urlsplit(ctx.endpoint_url).hostname or "").lower() == "api.github.com"
        if is_api_host:
            prefer = "rest"
        order = ["atom", "rest"] if prefer == "atom" else ["rest", "atom"]
        attempts: list[dict] = []
        parsed: dict | None = None
        channel = None
        out = None
        det = None
        for name in order:
            if name == "rest":
                url = REST_URL.format(repo=repo, n=max(5, min(100, int(ctx.max_items) or 30)))
                accept = "application/vnd.github+json, application/json;q=0.9"
            else:
                url = ATOM_URL.format(repo=repo)
                accept = "application/atom+xml, application/xml;q=0.9, */*;q=0.5"
            page_ctx = ctx if url == ctx.endpoint_url else _with_url(ctx, url)
            outc, early = fetch_once(page_ctx, accept=accept,
                                     etag=ctx.etag if page_ctx is ctx else None,
                                     last_modified=ctx.last_modified if page_ctx is ctx else None,
                                     extra_headers={"Accept-Language": "en"})
            if early is not None:
                attempts.append({"channel": name, "ok": False,
                                 "error": early.error_type, "reason": early.reason_code})
                out = outc or out
                continue
            if outc.not_modified:
                return not_modified_result(ctx, outc)
            detc = detect_encoding_or_text(outc.content, outc.content_type)
            if name == "rest":
                try:
                    doc = json.loads(outc.content.decode(detc.encoding or "utf-8", "replace"))
                except Exception as exc:  # noqa: BLE001
                    attempts.append({"channel": name, "ok": False,
                                     "error": "JSON_PARSE_ERROR", "detail": str(exc)[:120]})
                    out, det = outc, detc
                    continue
                cand = parse_releases_rest(doc, repo=repo)
            else:
                cand = parse_releases_atom(outc.content, repo=repo)
            attempts.append({"channel": name, "ok": bool(cand.get("ok")),
                             "entries": cand.get("entry_count"),
                             "error": cand.get("parse_error")})
            out, det = outc, detc
            if cand.get("ok"):
                parsed, channel = cand, name
                break
            if ctx.budget.remaining <= 0:
                break

        if out is None:
            return AdapterResult(ok=False, error_type=ErrorType.INTERNAL.value,
                                 reason_code="NO_RESPONSE",
                                 error_message="atom 与 REST 都没有取到响应",
                                 levels={"sample_obtained": False, "sample_parsed": False})

        res = AdapterResult(ok=False, items=[], http_status=out.status, etag=out.etag,
                            last_modified=out.last_modified, requests_used=ctx.budget.used,
                            elapsed_ms=out.total_ms, bytes_received=out.bytes_received,
                            observed_format=det.fmt if det else None, final_url=out.final_url,
                            content_type=out.content_type,
                            encoding=det.encoding if det else None,
                            truncated=out.truncated,
                            levels={"sample_obtained": False, "sample_parsed": False},
                            raw={"detect": det.as_dict() if det else {},
                                 "repo": repo, "channel": channel, "attempts": attempts})
        if parsed is None or not parsed.get("ok"):
            res.error_type = ErrorType.PARSE.value
            res.reason_code = "RELEASES_PARSE_ERROR"
            res.error_message = "atom 与 REST 通道都没有解析出 release 条目"
            res.add_issue("PARSE_EMPTY", severity="error", field_="endpoint",
                          message=str(attempts)[:400])
            res.note = res.error_message
            return res

        items: list[CollectedItem] = []
        for rel in parsed["releases"][: max(1, int(ctx.max_items))]:
            tag = (rel.get("tag") or "").strip()
            name = (rel.get("name") or "").strip()
            url = rel.get("url") or ""
            if not url and not tag:
                continue
            title = tag if not name or name == tag else ("%s · %s" % (tag or rel.get("url"), name))
            items.append(CollectedItem(
                url=url or ("https://github.com/%s/releases/tag/%s" % (repo, tag)),
                title=title[:400],
                summary=(rel.get("body_summary") or "")[:BODY_SUMMARY_CHARS],
                content_html="",
                published_at=_dt(rel.get("published_at") or rel.get("published_at_iso")),
                guid=(tag or rel.get("entry_id") or "")[:300] or None,
                language="en",
                tags=[t for t in (tag, "prerelease" if rel.get("prerelease") else None) if t],
                content_type_hint="版本发布",
                raw={"repo": repo, "tag": tag, "release_name": name,
                     "published_at": rel.get("published_at"),
                     "prerelease": rel.get("prerelease"),
                     "prerelease_known": rel.get("prerelease_known"),
                     "draft": rel.get("draft"),
                     "body_chars": rel.get("body_chars"),
                     "assets_count": rel.get("assets_count"),
                     "channel": channel},
            ))
        res.items = items
        res.sample_count = len(parsed["releases"])
        # release 源的价值在"有 tag 且有发布时间"，缺一样就不能算解析成功
        with_tag = sum(1 for r in parsed["releases"] if r.get("tag"))
        with_date = sum(1 for r in parsed["releases"] if r.get("published_at"))
        res.levels["sample_obtained"] = len(parsed["releases"]) >= 1
        res.levels["sample_parsed"] = bool(items and with_tag >= 1 and with_date >= 1)
        res.ok = res.levels["sample_parsed"]
        res.date_available = with_date >= 1
        res.date_source = "github_release_published_at" if with_date else None
        res.text_chars = sum(len(i.title) + len(i.summary) for i in items)
        res.raw["coverage"] = {"releases": len(parsed["releases"]), "with_tag": with_tag,
                              "with_date": with_date,
                              "with_body": sum(1 for r in parsed["releases"]
                                               if (r.get("body_chars") or 0) > 0),
                              "prerelease_known": any(r.get("prerelease_known")
                                                      for r in parsed["releases"])}
        if channel == "atom":
            res.add_issue("PRERELEASE_UNKNOWN", severity="info", field_="prerelease",
                          message="releases.atom 不含 prerelease 字段：按 None 记录，不猜测")
        if not res.ok:
            res.error_type = ErrorType.PARSE.value
            res.reason_code = "RELEASES_INCOMPLETE"
            res.error_message = "release 条目缺少 tag 或发布时间"
            res.add_issue("PARSE_INCOMPLETE", severity="warning", field_="items",
                          message=res.error_message)
        res.note = "%s 通道 · %d 个 release（tag+date 覆盖 %d/%d）" % (
            channel or "-", len(items), min(with_tag, with_date), len(parsed["releases"]))
        res.detail_url = items[0].url if items else None
        return res


def _with_url(ctx: AdapterContext, url: str) -> AdapterContext:
    from dataclasses import replace
    return replace(ctx, endpoint_url=url)


ADAPTER = GithubReleasesAdapter()
