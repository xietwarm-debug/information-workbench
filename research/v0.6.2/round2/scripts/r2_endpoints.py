"""
r2_endpoints.py —— R2-01：为"结构化采集端点其实指向发布网页/API 文档页"的来源派生机器端点，
并逐条做一次真实网络验证。

缺陷原貌（审计复算，见 r2_repro/before.json）：
  * 19 条记录的 `collection_endpoints` 指向 `https://github.com/{owner}/{repo}/releases`
    ——这是**给人看的 HTML 发布页**，不是机器端点（无条目时间、无稳定结构、无分页契约）；
  * `src_r2_uk_find_a_tender_ocds` 指向 `/apidocumentation/1.0/GET-ocdsRecordPackages`
    ——这是**文档页**，调它永远拿不到采购公告数据。

处理原则（三条，任何一条不满足即视为本项未通过）：
1. **只增不删**：原始研究入口（`publication_url` 与原始 `collection_endpoints`）逐字保留，
   派生端点写进 `alt_endpoints`/`derived_endpoints`；原始 HTML 页继续作为人工核验与
   robots 判定入口存在，绝不因为"我找到了 API"就把研究者给的一手线索删掉。
2. **机器端点必须能解释增量**：GitHub 用 `releases.atom`（`updated` 即发布时间，
   天然按时间倒序，无需分页）或 `api.github.com/repos/{o}/{r}/releases`
   （`per_page` + `Link` rel="next" 分页，`If-None-Match`/ETag 增量）；OCDS 用官方
   release package 资源 `…/api/1.0/ocdsReleasePackages`（`updatedFrom/updatedTo` 时间窗 +
   `cursor` 翻页）。
3. **没样本就是没样本**：`SAMPLE_VALIDATED` 只在"解析出 ≥1 条带发布时间的真实条目"时赋值；
   取不到就保持 `disabled` 并把失败原因写进台账与产物。

产物：`research/v0.6.2/round2/data/r2_endpoint_derivation.json`
"""
from __future__ import annotations

import collections
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

import r2_common as C
import r2_schema as S

GH_RELEASES = re.compile(r"^https?://github\.com/([^/]+)/([^/]+)/releases/?$", re.I)
ATOM_NS = "{http://www.w3.org/2005/Atom}"

FTS_LIST = "https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages"
OCDS_SOURCE = "src_r2_uk_find_a_tender_ocds"


# ---------------------------------------------------------------- 派生规则
def derive_github(owner: str, repo: str) -> dict:
    return {
        "primary_machine_endpoint": "https://github.com/%s/%s/releases.atom" % (owner, repo),
        "alt_machine_endpoints": ["https://api.github.com/repos/%s/%s/releases" % (owner, repo)],
        "endpoint_kind": "github_releases",
        "adapter": "github_releases",
        "adapter_config": {
            "feed_url": "https://github.com/%s/%s/releases.atom" % (owner, repo),
            "api_url": "https://api.github.com/repos/%s/%s/releases" % (owner, repo),
            "pagination": "atom 无分页（固定最近 10 条）；api 用 per_page(≤100)+Link rel=next",
            "incremental": "atom: 用 <entry><updated> 水位线去重；api: If-None-Match/ETag + since",
            "auth": "atom 免认证；api 未认证 60 次/小时（建议注入 GITHUB_TOKEN）",
            "requires_token_for_api": True,
        },
    }


def derive_ocds() -> dict:
    return {
        "primary_machine_endpoint": FTS_LIST + "?updatedFrom={iso8601}&limit=100",
        "alt_machine_endpoints": [FTS_LIST + "?cursor={cursor}&updatedFrom={iso8601}&limit=100"],
        "endpoint_kind": "json_api",
        "adapter": "json_generic",
        "adapter_config": {
            "format": "OCDS 1.1 release packages (json)",
            "params": {"updatedFrom": "ISO8601", "updatedTo": "ISO8601（可省略，服务端补 now）",
                       "limit": "≤100", "cursor": "上一页返回的 page.next 中的游标",
                       "stages": "可选，过滤招标阶段"},
            "pagination": "cursor（响应 packages[].uri 与 page.next 里带 cursor）",
            "incremental": "updatedFrom/updatedTo 时间窗；游标翻完即本轮结束",
            "extract": "releases[].tender.value / buyer / awards / tender.classification(CPV)",
            "auth": "免认证，无 API key",
        },
    }


# ---------------------------------------------------------------- 解析
def parse_atom(text: str) -> dict:
    """解析 releases.atom，返回条目数与首条关键字段（发布时间可得性是验收点）。"""
    out = {"entries": 0, "items": [], "date_available": False}
    try:
        root = ET.fromstring(text)
    except Exception as e:  # noqa: BLE001
        out["parse_error"] = "%s: %s" % (type(e).__name__, e)
        return out
    for e in root.findall(ATOM_NS + "entry")[:10]:
        title = (e.findtext(ATOM_NS + "title") or "").strip()
        updated = (e.findtext(ATOM_NS + "updated") or "").strip()
        link = ""
        for ln in e.findall(ATOM_NS + "link"):
            if ln.get("rel") in (None, "alternate"):
                link = ln.get("href") or ""
                break
        content = e.findtext(ATOM_NS + "content") or ""
        out["items"].append({"title": title, "published": updated, "url": link,
                             "content_chars": len(content),
                             "content_head": re.sub(r"<[^>]+>", " ", content)[:240].strip()})
    out["entries"] = len(out["items"])
    out["date_available"] = any(i["published"] for i in out["items"])
    return out


def parse_ocds(text: str) -> dict:
    import json as _json
    out = {"entries": 0, "items": [], "date_available": False}
    try:
        doc = _json.loads(text)
    except Exception as e:  # noqa: BLE001
        out["parse_error"] = "%s: %s" % (type(e).__name__, e)
        return out
    pkgs = doc.get("packages") or []
    releases = doc.get("releases") or []
    for p in pkgs[:5]:
        for r in (p.get("releases") or [])[:1]:
            releases.append(r)
    out["n_packages"] = len(pkgs)
    out["n_releases"] = len(releases)
    for r in releases[:5]:
        tender = r.get("tender") or {}
        value = tender.get("value") or {}
        buyer = r.get("buyer") or {}
        out["items"].append({
            "ocid": r.get("ocid"),
            "date": r.get("date"),
            "title": (tender.get("title") or "")[:160],
            "buyer": buyer.get("name"),
            "value_amount": value.get("amount"),
            "value_currency": value.get("currency"),
            "classification": ((tender.get("classification") or {}).get("id")),
            "stage": tender.get("status"),
        })
    out["entries"] = len(out["items"])
    out["date_available"] = any(i["date"] for i in out["items"])
    out["page_next"] = ((doc.get("page") or {}).get("next"))
    out["uri"] = doc.get("uri")
    return out


# ---------------------------------------------------------------- 主流程
def main() -> int:
    records = C.load_json(C.DATA / "round2_normalized.json")
    by_id = {r["source_id"]: r for r in records}
    before = C.load_json(C.REPRO / "before.json")
    gh_ids = [h["source_id"] for h in before["recomputed"]["github_releases_html"]]
    gh_info = {h["source_id"]: h for h in before["recomputed"]["github_releases_html"]}

    budget = C.Budget()
    results: list[dict] = []

    # ---- 1. 19 条 GitHub releases HTML 入口
    for sid in sorted(gh_ids):
        rec = by_id[sid]
        info = gh_info[sid]
        orig_eps = list(rec.get("collection_endpoints") or [])
        primary_is_html_gh = bool(GH_RELEASES.match(orig_eps[0] or ""))
        d = derive_github(info["owner"], info["repo"])
        atom_url = d["primary_machine_endpoint"]
        r = C.probe(atom_url, source_id=sid, purpose="verify_atom_endpoint", budget=budget,
                    accept="application/atom+xml, application/xml;q=0.9",
                    save_as="github_atom/%s.xml" % sid, phase="endpoint_verify")
        parsed = parse_atom(r["text"]) if r["ok"] else {"entries": 0, "items": [],
                                                        "date_available": False}
        if parsed["entries"] >= 1 and parsed["date_available"]:
            vstatus = "SAMPLE_VALIDATED"
        elif r["ok"]:
            vstatus = "ENDPOINT_REACHABLE"
        elif r["http_status"] in (403, 451):
            vstatus = "RESTRICTED"
        elif r["http_status"] in (404, 410):
            vstatus = "DEPRECATED"
        else:
            vstatus = "UNVERIFIED"
        results.append({
            "source_id": sid,
            "kind": "github_releases",
            "primary_endpoint_is_html_gh": primary_is_html_gh,
            "original_research_entry": {
                "publication_url": rec.get("publication_url"),
                "collection_endpoints": orig_eps,
                "collection_methods": rec.get("collection_methods"),
                "note": "原始研究入口逐字保留（不删除、不改写）",
            },
            "derived": d,
            "attempt": {
                "requested_url": atom_url,
                "final_url": r["final_url"],
                "mime": r["mime"],
                "http_status": r["http_status"],
                "elapsed_ms": r["elapsed_ms"],
                "bytes": r["bytes"],
                "requests": 1,
                "rate_limit_headers": r["rate_limit_headers"],
            },
            "sample": {
                "entries": parsed["entries"],
                "date_available": parsed["date_available"],
                "latest_published": (parsed["items"][0]["published"] if parsed["items"] else None),
                "items": parsed["items"][:3],
            },
            "verification_status_after": vstatus,
            "enable_decision": "eligible_for_manual_admission" if vstatus == "SAMPLE_VALIDATED"
                               else "keep_disabled",
            "failure": None if vstatus == "SAMPLE_VALIDATED" else {
                "stage": "probe" if not r["ok"] else "parse",
                "reason": r.get("error") or ("http_%s" % r["http_status"]) if not r["ok"]
                          else "parsed_but_no_dated_entry",
            },
        })

    # ---- 2. OCDS 文档页 -> 官方 release package 资源
    rec = by_id[OCDS_SOURCE]
    d = derive_ocds()
    url = FTS_LIST + "?limit=100"
    r = C.probe(url, source_id=OCDS_SOURCE, purpose="verify_ocds_release_packages", budget=budget,
                accept="application/json", save_as="ocds/fts_release_packages_p1.json",
                phase="endpoint_verify", timeout=60)
    parsed = parse_ocds(r["text"]) if r["ok"] else {"entries": 0, "items": [], "date_available": False}
    vstatus = ("SAMPLE_VALIDATED" if parsed["entries"] >= 1 and parsed["date_available"]
               else ("ENDPOINT_REACHABLE" if r["ok"] else
                     ("RESTRICTED" if r["http_status"] in (403, 451) else "UNVERIFIED")))
    results.append({
        "source_id": OCDS_SOURCE,
        "kind": "ocds_release_packages",
        "primary_endpoint_is_doc_page": "apidocumentation" in (rec["collection_endpoints"][0] or ""),
        "original_research_entry": {
            "publication_url": rec.get("publication_url"),
            "collection_endpoints": list(rec.get("collection_endpoints") or []),
            "api_documentation_url": rec.get("api_documentation_url"),
            "note": "原文档页入口保留（作为契约文档与人工核验入口），派生端点另存",
        },
        "derived": d,
        "attempt": {
            "requested_url": url, "final_url": r["final_url"], "mime": r["mime"],
            "http_status": r["http_status"], "elapsed_ms": r["elapsed_ms"], "bytes": r["bytes"],
            "requests": 1, "rate_limit_headers": r["rate_limit_headers"],
            "server_echo_uri": parsed.get("uri"),
        },
        "sample": {
            "entries": parsed["entries"], "date_available": parsed["date_available"],
            "latest_published": (parsed["items"][0]["date"] if parsed["items"] else None),
            "n_packages": parsed.get("n_packages"), "n_releases": parsed.get("n_releases"),
            "page_next": parsed.get("page_next"),
            "items": parsed["items"][:3],
        },
        "verification_status_after": vstatus,
        "enable_decision": "eligible_for_manual_admission" if vstatus == "SAMPLE_VALIDATED"
                           else "keep_disabled",
        "failure": None if vstatus == "SAMPLE_VALIDATED" else {"stage": "probe", "reason": r.get("error")},
    })

    # ---- 汇总
    status_counts = collections.Counter(x["verification_status_after"] for x in results)
    gh_res = [x for x in results if x["kind"] == "github_releases"]
    out = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "defect": "R2-01：结构化采集端点仍包含发布网页与 API 文档页",
        "policy": {
            "original_entry_kept": "publication_url / 原 collection_endpoints 逐字保留",
            "sample_validated_rule": "≥1 条真实条目且发布时间可得；否则不得标 SAMPLE_VALIDATED",
            "disabled_rule": "未取得真实样本 → enabled=false 且在产物中记录失败原因",
        },
        "budget": budget.snapshot(),
        "summary": {
            "github_html_endpoints": len(gh_res),
            "github_sample_validated": sum(1 for x in gh_res
                                           if x["verification_status_after"] == "SAMPLE_VALIDATED"),
            "github_failed": sum(1 for x in gh_res
                                 if x["verification_status_after"] != "SAMPLE_VALIDATED"),
            "ocds_derived": True,
            "ocds_sample_validated": results[-1]["verification_status_after"] == "SAMPLE_VALIDATED",
            "status_counts": dict(status_counts),
            "total_records_touched": len(results),
            "total_requests": budget.total,
        },
        "results": results,
    }
    C.dump_json(C.DATA / "r2_endpoint_derivation.json", out)

    print("[endpoints] github=%d validated=%d failed=%d | ocds=%s | requests=%d"
          % (out["summary"]["github_html_endpoints"], out["summary"]["github_sample_validated"],
             out["summary"]["github_failed"],
             results[-1]["verification_status_after"], budget.total))
    for x in results:
        if x["verification_status_after"] != "SAMPLE_VALIDATED":
            print("   FAILED", x["source_id"], x["attempt"]["http_status"], x["failure"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
