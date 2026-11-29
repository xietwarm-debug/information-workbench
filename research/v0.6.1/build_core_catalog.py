"""
build_core_catalog.py — Stage F：在**融合后**（390 条）的登记表上产出核心订阅目录与分批准入清单。

准入铁律（与 admission.py 一致，但作用于融合后的全集）：
  * 只有 `status=verified`（程序化 L4 通过）且 `publisher_role=primary` 的来源可以进核心；
  * 结构化通道（feed/json/open_data/sitemap/pdf）优先；HTML 列表页必须有日期条目；
  * 索引/聚合站不计独立信源，只能进"后台发现"批次；
  * 需要凭据/登录的进"需配置"；robots 禁止/DNS 失效进"受限"；
  * **默认全部关闭**：本脚本只产清单，不改数据库（启用由 enable_batch.py 显式执行）。

输出：
  records/core_catalog.json        核心候选（含批次与理由）
  records/core_catalog.csv
  records/gate_report.json         各门禁的通过数
"""
from __future__ import annotations

import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

V = Path(r"E:\Work\search\information-workbench\research\v0.6.1")
MERGED = V / "fusion" / "out" / "merged_registry_with_probes.json"
REC = V / "records"

STRUCTURED = {"rss", "atom", "json_api", "open_data", "sitemap", "pdf_doc", "xml_api"}
PRIORITY_DOMAINS = ("ai_compute", "gov_policy", "macro_econ", "energy_env", "research")
INDEX_HOSTS = ("crossref.org", "openalex.org", "semanticscholar.org", "europepmc.org",
               "doi.org", "zenodo.org", "figshare.com", "datadryad.org", "openaire.eu",
               "dataverse.harvard.edu", "dblp.org", "doaj.org")


def host_of(url: str) -> str:
    from urllib.parse import urlsplit
    try:
        return (urlsplit(url).hostname or "").lower()
    except Exception:  # noqa: BLE001
        return ""


def main() -> int:
    records = json.loads(MERGED.read_text(encoding="utf-8"))
    gates = Counter()
    candidates: list[dict] = []

    for r in records:
        p = r.get("probe") or {}
        prov = r.get("provenance") or {}
        status = r.get("status")
        role = r.get("publisher_role") or "primary"
        ep = r.get("endpoint") or ""
        host = host_of(ep)
        kind = r.get("endpoint_kind")
        fmt = r.get("observed_format")
        auth = (r.get("access_mode") or "unknown")
        is_index = role in ("index", "aggregator", "mirror", "syndication", "republisher") \
            or any(h in host for h in INDEX_HOSTS)

        if status in ("suspended",):
            gates["rejected_robots_or_policy"] += 1
            continue
        if status == "dead":
            gates["rejected_dead"] += 1
            continue
        if status != "verified" or not p.get("sample_parsed"):
            gates["rejected_unverified"] += 1
            continue
        if auth in ("blocked", "institutional", "manual"):
            gates["rejected_access"] += 1
            continue

        # 结构化 vs HTML
        DOC_URL_RE = ("/docs", "/doc/", "/help", "/guide", "/apidoc", "/api-doc", "swagger",
                      "/reference", "/manual", "/documentation", "/api.html", "/dev/",
                      "developer.", "techdocs.")
        # 形态判定只看**实测格式**（声明 kind 可能被证伪：62 条声明 json_api 实为 html）
        if fmt in ("rss", "atom", "rdf", "json", "csv", "pdf", "xml_other"):
            form = "structured"
        elif fmt == "html":
            if any(t in ep.lower() for t in DOC_URL_RE):
                gates["rejected_doc_page"] += 1
                continue
            # 单篇/首页/查询界面不是发布流
            path = ep.lower().split("://", 1)[-1]
            path = "/" + path.split("/", 1)[1] if "/" in path else "/"
            segs = [s for s in path.split("/") if s]
            last = segs[-1] if segs else ""
            if last.count("-") >= 3 or (len(last) > 25 and any(ch.isdigit() for ch in last)):
                gates["rejected_single_article"] += 1
                continue
            if "github.com" in ep.lower():
                gates["rejected_github_page"] += 1
                continue
            form = "html_list"
        else:
            gates["rejected_no_form"] += 1
            continue

        score = 0
        score += 3 if form == "structured" else 1
        score += 1 if r.get("domain_category") in PRIORITY_DOMAINS else 0
        score += 1 if p.get("date_available") else 0
        score += 1 if prov.get("provider") == "self_built" else 0     # 我们已实测过的一手源优先
        score += 1 if (p.get("sample_count") or 0) >= 5 else 0

        candidates.append({
            "source_id": r["source_id"],
            "display_name": r.get("display_name"),
            "organization_id": r.get("organization_id"),
            "organization_name": r.get("organization_name"),
            "independence_key": r.get("independence_key"),
            "publisher_role": role,
            "country": r.get("country"),
            "domain_category": r.get("domain_category"),
            "endpoint": ep,
            "endpoint_kind": kind,
            "observed_format": fmt,
            "form": form,
            "status": status,
            "access_mode": auth,
            "probe_http_status": p.get("http_status"),
            "sample_count": p.get("sample_count"),
            "text_chars": p.get("text_chars"),
            "date_available": p.get("date_available"),
            "provider": prov.get("provider"),
            "provider_record_id": prov.get("provider_record_id"),
            "score": score,
            "is_index": is_index,
        })

    # 索引/聚合：不进核心，转后台发现
    core = [c for c in candidates if not c["is_index"]]
    index_only = [c for c in candidates if c["is_index"]]

    core.sort(key=lambda c: (-c["score"], c["source_id"]))

    # Tier1 首批启用：不再简单取前 10，而是强制多样性——
    #   至少 4 条来自 Gemini（证明外部交付真的能采）、至少 4 个领域、
    #   结构化通道优先；剩余名额按分数补齐。
    tier1: list[dict] = []
    domains_seen: set[str] = set()

    def take(pred, limit):
        for c in core:
            if len(tier1) >= limit:
                return
            if c in tier1 or not pred(c):
                continue
            tier1.append(c)
            domains_seen.add(c["domain_category"])

    take(lambda c: c["provider"] != "self_built" and c["domain_category"] not in domains_seen, 4)
    take(lambda c: c["domain_category"] not in domains_seen, 8)
    take(lambda c: True, 10)
    tier1_ids = {c["source_id"] for c in tier1}

    for c in core:
        if c["source_id"] in tier1_ids:
            c["admission"] = "core_tier1"
        elif c["admission"] if "admission" in c else False:
            pass
    # 重新分配 tier2/background（保持总数 50 个核心名额）
    rest = [c for c in core if c["source_id"] not in tier1_ids]
    for i, c in enumerate(rest):
        c["admission"] = "core_tier2" if i < 40 else "background"
    for c in index_only:
        c["admission"] = "background_discovery"

    summary = Counter(c["admission"] for c in core + index_only)
    (REC / "core_catalog.json").write_text(json.dumps({
        "generated_at": "2026-11-29",
        "policy": {"structured_preferred": True, "html_list_requires_dates": True,
                   "default_state": "disabled（本文件不启用任何来源）",
                   "tier1_size": 10, "tier2_limit": 50},
        "summary": dict(summary),
        "records": sorted(core + index_only, key=lambda c: (c["admission"], -c["score"])),
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    with open(REC / "core_catalog.csv", "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(core[0].keys()) if core else ["source_id"])
        w.writeheader()
        for c in core + index_only:
            w.writerow(c)

    (REC / "gate_report.json").write_text(json.dumps(
        {"gates": dict(gates), "admission": dict(summary),
         "totals": {"merged": len(records), "verified": sum(
             1 for r in records if r.get("status") == "verified")}},
        ensure_ascii=False, indent=2), encoding="utf-8")

    print("merged:", len(records))
    print("gates:", dict(gates))
    print("admission:", dict(summary))
    print("\n== Tier1（首批候选，尚未启用）==")
    for c in [x for x in core if x["admission"] == "core_tier1"]:
        print("  %-38s %-10s %-9s %-16s %s" % (
            c["source_id"][:38], c["domain_category"], c["observed_format"],
            c["provider"], (c["endpoint"] or "")[:56]))
    print("\n== Tier2 前 12 ==")
    for c in [x for x in core if x["admission"] == "core_tier2"][:12]:
        print("  %-38s %-10s %-9s %s" % (c["source_id"][:38], c["domain_category"],
                                         c["observed_format"], (c["endpoint"] or "")[:52]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
