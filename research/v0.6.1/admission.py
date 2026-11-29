"""
admission.py — Stage F：按"实际验证结果"给 251 条外部来源分批准入等级。

原则（写死在代码里，防止为了凑数放宽）：
1. **未通过 L4（样本可解析）的一律不进核心/后台批次**；
2. 需要凭据/登录/审批的，即使 L4 通过也只进"需配置"批次；
3. robots 禁止、DNS 失效、403 出口封锁 → "受限"；
4. 聚合站/索引库（Gemini 标 `INDEX_OR_AGGREGATOR`，或端点落在已知索引域）→ 不计入独立信源，
   并且不得进"核心"批次；
5. 证据落在第三方站（apis.io 等）而自称官方 → 强制人工复核，不进核心；
6. 单次探测 ≠ 长期稳定：核心批次只代表"可进入试运行"，不代表已验证稳定。

输出：
  records/admission_batches.json      每个来源的批次 + 判定依据
  records/admission_review.csv        必须人工处理的清单
  records/admission_summary.json      分批统计
"""
from __future__ import annotations

import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

V = Path(r"E:\Work\search\information-workbench\research\v0.6.1")
RAW = V / "gemini_raw" / "02_SOURCE_REGISTRY.json"
STAGE_C = V / "records" / "stage_c_final.json"
REC = V / "records"

INDEX_DOMAINS = ("crossref.org", "openalex.org", "semanticscholar.org", "europepmc.org",
                 "pubmed.ncbi.nlm.nih.gov", "doaj.org", "dblp.org", "zenodo.org",
                 "figshare.com", "datadryad.org", "archives-ouvertes.fr", "openaire.eu",
                 "dataverse.harvard.edu", "apis.io", "scholar.google.com", "researchgate.net")
THIRD_PARTY_EVIDENCE = ("apis.io", "rapidapi.com", "apiify.com", "publicapis.io")

PRIORITY_DOMAINS = ("AI与计算技术", "政策与法律", "金融与投资", "经济与商业", "能源与环境")
NICHE_DOMAINS = ("历史与文化", "农业与食品", "职业与教育")


def _host(url: str) -> str:
    try:
        from urllib.parse import urlsplit
        return (urlsplit(url).hostname or "").lower()
    except Exception:  # noqa: BLE001
        return ""


def _list_quality(rec: dict) -> tuple[int, int]:
    """取探测记录里的列表质量：(links, dated_links)。"""
    q = ((rec.get("parse") or {}).get("list_quality") or {})
    return int(q.get("links") or 0), int(q.get("dated_links") or 0)


LIST_SEGMENTS = ("/news", "/blog", "/press", "/newsroom", "/releases", "/release-notes",
                 "/changelog", "/updates", "/bulletin", "/bulletins", "/archive", "/notices",
                 "/announcements", "/publications", "/research", "/reports", "/data", "/api",
                 "/feed", "/rss", "/atom", "/index", "/list", "/articles", "/posts",
                 "/documents", "/filings", "/insights", "/statistics", "/indicators")
ARTICLE_HINT = ("/news/", "/post/", "/article/", "/blog/", "/press-release/", "/detail")


ARTICLE_HINT = ("/news/", "/post/", "/article/", "/blog/", "/press-release/", "/detail",
                "/publication/", "/publications/", "/pubs/", "/press/")
FEED_INDEX_HINT = ("feeds.htm", "feeds.html", "rss-feeds", "/rss/", "feed-list")


def _listing_like(url: str) -> bool:
    """判断端点是否像"栏目/列表/数据入口"，而不是单篇文章、仓库主页或 feed 目录页。"""
    low = (url or "").lower().rstrip("/")
    path = low.split("://", 1)[-1]
    path = "/" + path.split("/", 1)[1] if "/" in path else "/"
    if path in ("/", ""):
        return False                                  # 站点首页不是发布流
    # 1) 先排除"单篇"：/news/xxx-slug、/publication/xxx、最后一段含 3+ 连字符或年份
    segs = [s for s in path.split("/") if s]
    last = segs[-1] if segs else ""
    if any(h.rstrip("/") + "/" in path + "/" for h in ARTICLE_HINT) and last.count("-") >= 2:
        return False
    if last.count("-") >= 3 or (len(last) > 25 and any(ch.isdigit() for ch in last)):
        return False
    # 2) feed 目录页不是发布流（它是"feed 的索引"）
    if any(h in path for h in FEED_INDEX_HINT):
        return False
    # 3) 再认列表/栏目
    if any(seg in path for seg in LIST_SEGMENTS):
        return True
    return len(segs) <= 2


def classify(rec: dict, src: dict) -> dict:
    lv = rec.get("levels") or {}
    g = rec.get("gemini") or {}
    auth = str(g.get("authentication") or "NONE")
    stage = (rec.get("failure") or {}).get("stage")
    endpoint = rec.get("resolved_endpoint") or rec.get("endpoint") or ""
    host = _host(endpoint)
    fmt = rec.get("observed_format")
    evidence = [e for e in (src.get("verification_evidence_urls") or []) if isinstance(e, str)]
    reasons: list[str] = []
    links, dated = _list_quality(rec)

    if stage == "policy":
        return {"class": "restricted", "reasons": ["robots.txt 明确禁止"]}
    if stage == "dns":
        return {"class": "restricted", "reasons": ["DNS 解析失败"]}
    if not lv.get("endpoint_reachable") and (rec.get("http_status") or 0) == 403:
        return {"class": "restricted", "reasons": ["HTTP 403：需凭据或出口被封"]}

    is_index = (g.get("source_type") == "INDEX_OR_AGGREGATOR"
                or any(d in host for d in INDEX_DOMAINS))
    third_party = any(any(t in e for t in THIRD_PARTY_EVIDENCE) for e in evidence)

    if not lv.get("sample_parsed"):
        if lv.get("sample_obtained"):
            return {"class": "needs_adapter", "reasons": ["取到样本但字段/正文不足"]}
        if auth != "NONE":
            return {"class": "needs_config", "reasons": ["未带凭据，需配置认证：%s" % auth]}
        return {"class": "unavailable", "reasons": ["入口可达但无条目/内容"]}

    # ---- 以下均 L4 通过 ----
    # HTML 页面的"可解析"有三种形态，必须分开：
    #   strong  ：feed/json/csv/pdf/xml → 结构化通道
    #   listish ：HTML 且有带日期条目，或链接量足够且正文够长 → 真列表页（需选择器，可采）
    #   doc_like：URL 是文档/帮助/Swagger 页，或 HTML 无日期且链接稀少 → 不是发布流
    DOC_URL_RE = ("/docs", "/doc/", "/help", "/guide", "/apidoc", "/api-doc", "swagger",
                  "/reference", "/manual", "/documentation", "/api.html", "/api/", "/dev/")
    if fmt in ("rss", "atom", "rdf", "json", "csv", "pdf", "xml_other"):
        form = "strong"
        is_doc_url = False
    else:
        is_doc_url = any(t in endpoint.lower() for t in DOC_URL_RE)
        listish = (dated >= 1) or (links >= 10 and int(((rec.get("parse") or {})
                                                        .get("list_quality") or {})
                                                       .get("best_text_len") or 0) >= 600)
        form = "doc_like" if (is_doc_url or not listish) else "listish"
        reasons.append("HTTP 形态=%s（links=%d dated=%d）" % (form, links, dated))

    if is_index:
        reasons.append("索引/聚合（不计入独立信源）")
        return {"class": "background", "reasons": reasons}
    if third_party:
        return {"class": "manual_review", "reasons": ["核验证据落在第三方站，需人工确认官方性"]}
    if form == "doc_like" or (form != "strong" and is_doc_url):
        reasons.append("疑似文档/说明页，不是发布流（需换端点）")
        return {"class": "needs_endpoint", "reasons": reasons}
    # GitHub 仓库/组织页：真实可采入口是 releases.atom（Stage C 的端点修正已验证）
    if "github.com" in endpoint and not endpoint.endswith(".atom"):
        sug = endpoint.rstrip("/") + "/releases.atom"
        reasons.append("GitHub 页面不是发布流，建议端点：%s" % sug)
        return {"class": "needs_endpoint", "reasons": reasons,
                "suggested_endpoint": sug}
    # 单篇文章 / 首页 / 查询界面都不是"可轮询的来源"
    if form != "strong" and not _listing_like(endpoint):
        reasons.append("端点不是栏目/列表页（单篇或首页），无法持续增量采集")
        return {"class": "needs_endpoint", "reasons": reasons}
    if auth in ("LOGIN_REQUIRED", "APPROVAL_REQUIRED", "API_KEY_APPROVAL",
                "API_KEY_PAID_OR_FREE_TIER", "OAUTH2_FREE"):
        return {"class": "needs_config", "reasons": ["需要凭据/审批/计费：%s" % auth]}
    if auth in ("API_KEY_FREE", "TOKEN_OPTIONAL"):
        return {"class": "needs_config", "reasons": ["可免费申请 key，带 key 后才能生产采集"]}

    dom = g.get("domain") or ""
    tier = str(g.get("quality_tier") or "C")

    # ---- 综合打分：可采性强度 + 价值档 + 领域优先级 ----
    # 只要不是结构化通道（HTML 列表页），就必须靠"价值 + 优先级"补足才能进核心，
    # 避免把"能抓但要写选择器"的页面一股脑塞进核心批次。
    score = 0
    score += 4 if form == "strong" else 2 if form == "listish" else 0
    score += {"S": 2, "A": 1, "B": 0, "C": -1}.get(tier, 0)
    score += 1 if dom in PRIORITY_DOMAINS else 0
    score += 1 if g.get("source_type") in ("PRIMARY_RECORD", "PRIMARY_STATEMENT",
                                          "ORIGINAL_RECORD") else 0
    reasons.append("score=%d（form=%s, tier=%s, domain=%s）" % (score, form, tier, dom))

    if dom in NICHE_DOMAINS:
        return {"class": "on_demand", "reasons": reasons + ["专题性领域"]}
    if score >= 5:
        return {"class": "core", "reasons": reasons + ["高价值 + 可采性达标"]}
    if score >= 3:
        return {"class": "background", "reasons": reasons + ["中等：后台监控"]}
    return {"class": "on_demand", "reasons": reasons + ["低优先：按需"]}


def main() -> int:
    raw = {r["source_id"]: r for r in json.loads(RAW.read_text(encoding="utf-8-sig"))}
    stage_c = json.loads(STAGE_C.read_text(encoding="utf-8"))["sources"]

    out = {}
    for sid, rec in stage_c.items():
        d = classify(rec, raw[sid])
        g = rec.get("gemini") or {}
        out[sid] = {"source_id": sid, "class": d["class"], "reasons": d["reasons"],
                    "endpoint": rec.get("resolved_endpoint") or rec.get("endpoint"),
                    "observed_format": rec.get("observed_format"),
                    "domain": g.get("domain"), "quality_tier": g.get("quality_tier"),
                    "authentication": g.get("authentication"),
                    "publisher_role": ("index" if g.get("source_type") == "INDEX_OR_AGGREGATOR"
                                       else "primary"),
                    "default_enabled_by_provider": g.get("default_enabled"),
                    "levels": rec.get("levels")}

    summary = Counter(v["class"] for v in out.values())
    by_class = defaultdict(list)
    for sid, v in out.items():
        by_class[v["class"]].append(sid)

    (REC / "admission_batches.json").write_text(
        json.dumps({"generated_at": "2026-11-29", "policy": {
            "note": "未通过 L4 不进核心/后台；需凭据/登录/审批只进需配置；robots/DNS/403 进受限；"
                    "索引聚合不计独立信源；第三方证据强制人工复核",
            "priority_domains": list(PRIORITY_DOMAINS),
            "niche_domains": list(NICHE_DOMAINS)},
            "classes": {k: sorted(v) for k, v in by_class.items()},
            "records": out, "summary": dict(summary)}, ensure_ascii=False, indent=2),
        encoding="utf-8")

    with open(REC / "admission_review.csv", "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["source_id", "class", "domain", "endpoint", "observed_format",
                    "authentication", "tier", "reasons"])
        for sid, v in sorted(out.items(), key=lambda x: (x[1]["class"], x[0])):
            if v["class"] in ("manual_review", "needs_config", "needs_adapter", "restricted"):
                w.writerow([sid, v["class"], v["domain"], v["endpoint"], v["observed_format"],
                            v["authentication"], v["quality_tier"], "；".join(v["reasons"])])

    (REC / "admission_summary.json").write_text(
        json.dumps({"summary": dict(summary),
                    "core_by_domain": dict(Counter(out[s]["domain"] for s in by_class["core"]))},
                   ensure_ascii=False, indent=2), encoding="utf-8")

    print("== 分批 ==")
    for k, v in sorted(summary.items(), key=lambda x: -x[1]):
        print("  %-14s %3d" % (k, v))
    print("\n== core 按领域 ==", dict(Counter(out[s]["domain"] for s in by_class["core"])))
    print("== core 前 20 ==")
    for sid in sorted(by_class["core"])[:20]:
        print("  %-42s %-10s %s" % (sid, out[sid]["observed_format"], out[sid]["endpoint"][:60]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
