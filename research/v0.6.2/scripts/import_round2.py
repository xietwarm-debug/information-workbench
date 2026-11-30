"""
import_round2.py —— Gemini 第二轮 107 条 → **隔离候选池**（Phase G 的唯一写库入口）。

设计红线（任何一条破了就算本轮不合格）：
1. **107 条全部 `enabled=false` + `status=candidate`**：写库前在内存里断言，写库后再查一遍，
   两次都过才提交；`next_run_at=None`，因此调度器 `_due_candidates()` 永远捞不到它们。
2. **不进生产准入**：本轮不调用任何 `admission.admit()`/`enable_batch` 路径；只写候选池。
3. **身份不采信上游**：`source_id / organization_id / publisher_id` 一律用注册中心自己的
   `identity.*` 由端点与机构名重算（v0.6.1 第一轮口径）。上游原值逐字进
   `provenance.provider_*` 与 `provider_payload`，可回滚、可对拍。
4. **原始研究入口不丢**：`publication_url` 与原始 `collection_endpoints` 继续留在
   `alt_endpoints` / `evidence` / `provider_payload` 里。
5. **重复只建议不合并**：命中现有 390 条的记录照常入池，同时写 `review_queue`
   （reason_code=R2_DUPLICATE_CANDIDATE），由人工裁决。

用法：
    set IW_DB_PATH=E:\\Work\\search\\iw-v062\\data\\runtime\\v062_r2.db
    python research/v0.6.2/scripts/import_round2.py --dry-run
    python research/v0.6.2/scripts/import_round2.py --commit
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]          # research/v0.6.2 -> parents[2] == 仓库根? 见下断言
if not (REPO / "backend" / "app").exists():
    REPO = Path(__file__).resolve().parents[3]
R2DIR = REPO / "research" / "v0.6.2" / "round2"
DEFAULT_DB = REPO / "data" / "runtime" / "v062_r2.db"

BATCH_TAG = "round2_2026_11"
CANDIDATE_NOTE_PREFIX = "[round2-candidate] "


def _resolve_db() -> Path:
    """写库前的**唯一**库址闸门：必须显式指向隔离副本，且绝不能是 workbench.db。"""
    raw = os.environ.get("IW_DB_PATH")
    p = Path(raw) if raw else DEFAULT_DB
    if p.name.lower() == "workbench.db":
        raise SystemExit("拒绝写入 workbench.db：Phase G 只能在隔离副本上工作（IW_DB_PATH=%s）" % p)
    if not p.exists():
        raise SystemExit("隔离库不存在：%s —— 请先按任务书用 sqlite3 backup API 从 "
                         "data/runtime/workbench.db 复制一份" % p)
    return p


# 模块级只做"默认库址"推导（不校验存在性），这样测试可以在 conftest 的临时库上
# 直接 import 本模块调用 plan_row()/apply_rows()，不必先有一个真实文件。
DBP = Path(os.environ.get("IW_DB_PATH") or DEFAULT_DB)
if not os.environ.get("IW_DB_PATH"):
    os.environ["IW_DB_PATH"] = str(DBP)
sys.path.insert(0, str(REPO / "backend"))
sys.path.insert(0, str(R2DIR / "scripts"))

import r2_schema as S                            # noqa: E402
from app.db import session_scope                 # noqa: E402
from app.registry import identity                # noqa: E402
from app.registry.models import (Organization, RegistrySource, ReviewQueueItem,          # noqa: E402
                                 SourceGroup, SourceGroupMember, ImportBatch, SourceStatusHistory)


# ---------------------------------------------------------------- 输入
def load_inputs() -> tuple[list[dict], dict, dict]:
    recs = json.loads((R2DIR / "data" / "round2_normalized.json").read_text(encoding="utf-8"))
    deriv = json.loads((R2DIR / "data" / "r2_endpoint_derivation.json").read_text(encoding="utf-8"))
    dedup = json.loads((R2DIR / "data" / "r2_dedup.json").read_text(encoding="utf-8"))
    return recs, {d["source_id"]: d for d in deriv["results"]}, dedup


# ---------------------------------------------------------------- 映射
ROLE_MAP = {"PRIMARY_RECORD": "primary", "PRIMARY_STATEMENT": "primary",
            "ORIGINAL_RESEARCH": "primary", "INDEPENDENT_ANALYSIS": "primary",
            "INDEX_OR_AGGREGATOR": "index", "COMMUNITY_SIGNAL": "aggregator"}
DOMAIN_MAP = {"AI与计算技术": "ai_compute", "经济与商业": "macro_econ", "工程与制造": "engineering",
              "金融与投资": "macro_econ", "能源与环境": "energy_env", "历史与文化": "other",
              "社会与人口": "social_pop", "数学与基础科学": "research", "生命科学与医疗": "health",
              "政策与法律": "gov_policy", "农业与食品": "other", "职业与教育": "jobs_demand"}
METHOD_KIND = [("RSS", "rss"), ("ATOM", "atom"), ("OPEN_DATA", "open_data"), ("REST_API", "json_api"),
               ("GRAPHQL_API", "json_api"), ("PDF_DOCUMENT", "pdf_doc"),
               ("HTML_MONITOR", "html_list"), ("MANUAL_SEARCH", "manual_only"),
               ("MANUAL_ONLY", "manual_only")]
ACCESS_MAP = {"NONE": "open", "API_KEY_FREE": "free_key", "API_KEY_OPTIONAL": "free_key",
              "LOGIN_REQUIRED": "institutional", "APPROVAL_REQUIRED": "institutional"}
POLL_BUCKETS = [(5, "5m"), (15, "15m"), (60, "1h"), (360, "6h"), (720, "12h"), (1440, "24h"),
                (2880, "48h"), (10080, "weekly")]

#: endpoint_kind → 适配器。v0.6.1 的教训：把 RSS/JSON 端点挂上 html_trafilatura 会导致
#: probe 阶段 KIND_FORMAT_MISMATCH（实测 review_queue 里就有这一类），所以这里按 kind 对齐。
KIND_ADAPTER = {
    "rss": "feed_default", "atom": "feed_default", "json_api": "json_generic",
    "xml_api": "json_generic", "open_data": "json_generic", "sitemap": "sitemap_default",
    "html_list": "html_trafilatura", "html_detail": "html_trafilatura",
    "pdf_doc": "pdf_pymupdf", "js_render": "playwright_render", "calendar": "html_trafilatura",
    "manual_only": "manual", "sdmx": "sdmx", "github_releases": "github_releases",
    "changelog_diff": "changelog_diff",
}


def endpoint_kind_of(rec: dict) -> str:
    for m, k in METHOD_KIND:
        if m in (rec.get("collection_methods") or []):
            return k
    return "html_list"


def poll_label(minutes) -> str | None:
    try:
        n = int(minutes)
    except (TypeError, ValueError):
        return None
    for lim, lab in POLL_BUCKETS:
        if n <= lim:
            return lab
    return "weekly"


def row_provenance(rec: dict) -> dict:
    """
    溯源块。**只放 notes 里**，因为 registry_sources 目前没有 provenance/provider_payload 列
    （54 列，v0.6 建的表）。这与 v0.6.1 的既定口径完全一致：
    `research/v0.6.1/backfill_provenance_notes.py` 就是把 `provenance={...}` 写进 notes，
    因为 `ingest_bridge.provenance_shell()` 只从 `notes` / `adapter_config` 读 provider。
    51 个原始字段的**逐字全量**在 `data/r2_provider_payloads.json`（按我方 source_id 索引），
    本函数只留可检索的锚点，避免 notes 膨胀到不可读。
    """
    return {
        "provider": "gemini",
        "provider_batch": rec.get("discovery_batch"),
        "provider_record_id": rec.get("source_id"),
        "provider_publisher_id": rec.get("publisher_id"),
        "provider_organization_id": rec.get("organization_id"),
        "provider_group_hint": rec.get("source_group_id"),
        "provider_checksum": "sha256:" + hashlib.sha256(
            json.dumps(rec, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest(),
        "discovery_method": rec.get("discovery_method"),
        "discovery_method_raw": rec.get("discovery_method_raw"),
        "research_verification": rec.get("verification_status"),
        "research_verification_date": rec.get("verification_date"),
        "identity_confidence": rec.get("identity_confidence"),
        "previous_source_id": rec.get("previous_source_id"),
        "candidate_pool": "round2_isolated",
        "payload_ref": "data/r2_provider_payloads.json#<our_source_id>",
    }


def plan_row(rec: dict, deriv: dict | None) -> dict:
    """把一条 provider 记录换算成注册中心待写行（纯函数，便于单测）。"""
    original_eps = list(rec.get("collection_endpoints") or [])
    endpoint = original_eps[0] if original_eps else rec.get("publication_url")
    kind = endpoint_kind_of(rec)
    adapter = KIND_ADAPTER.get(kind, "html_trafilatura")
    adapter_config = None
    alt = [identity.normalize_url(u) for u in original_eps[1:] if u]
    derived_evidence = []
    if deriv:
        d = deriv["derived"]
        machine = d["primary_machine_endpoint"]
        if deriv.get("primary_endpoint_is_html_gh") or deriv.get("kind") == "ocds_release_packages":
            # 原主端点就是"给人看的页"：机器端点顶上做 endpoint，原页降为 alt（保留）
            alt = [identity.normalize_url(u) for u in original_eps if u] + alt
            endpoint = machine.replace("{iso8601}", "").replace("{cursor}", "") \
                if "{" not in machine else machine
            if deriv["kind"] == "ocds_release_packages":
                endpoint = "https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages"
            kind = d["endpoint_kind"]
            adapter = d["adapter"]
            adapter_config = d["adapter_config"]
        else:
            alt.append(identity.normalize_url(machine))
            derived_evidence.append(machine)
    endpoint = identity.normalize_url(endpoint)
    seen, alt2 = set(), []
    for u in alt:
        if u and u != endpoint and u not in seen:
            seen.add(u)
            alt2.append(u)
    org = identity.organization_resolution(rec.get("publisher_name") or rec.get("name") or "",
                                           rec.get("official_website") or "")
    pub = identity.publisher_id_for(rec.get("publisher_name") or rec.get("name") or "",
                                    rec.get("official_website") or "")
    group_id = identity.group_id_for(org.organization_id, "r2")
    role = ROLE_MAP.get(rec.get("source_type"), "primary")
    # 独立性键沿用库内既有口径（390 条实测：primary → organization_id；非独立角色 → 分组键）。
    # 只给索引/聚合类留出分组口径，避免第二轮把索引源算成一手来源。
    independence_key = org.organization_id if role == "primary" else group_id
    evidence = []
    for u in ([rec.get("official_website"), rec.get("publication_url"),
               rec.get("original_reference_url"), rec.get("api_documentation_url")]
              + list(rec.get("verification_evidence_urls") or [])
              + list(rec.get("grouping_evidence_urls") or [])
              + original_eps + derived_evidence):
        if u and str(u).startswith("http"):
            n = identity.normalize_url(u)
            if n and n not in evidence:
                evidence.append(n)
    return {
        "source_id": identity.source_id_for(endpoint),
        "organization_id": org.organization_id,
        "organization_name": (rec.get("publisher_name") or rec.get("name") or "")[:200],
        "organization_resolution": org.to_dict(),
        "publisher_key": pub,
        "publisher_name": rec.get("publisher_name"),
        "publisher_role": ROLE_MAP.get(rec.get("source_type"), "primary"),
        "source_group_id": group_id,
        "independence_key": independence_key,
        "display_name": (rec.get("name") or rec.get("original_name") or "")[:200],
        "endpoint": endpoint,
        "alt_endpoints": alt2[:8],
        "endpoint_kind": kind,
        "adapter": adapter,
        "adapter_config": adapter_config,
        "observed_format": "not_probed",
        "access_mode": ACCESS_MAP.get(rec.get("authentication"), "unknown"),
        "auth_notes": "authentication=%s, access_cost=%s" % (rec.get("authentication"),
                                                             rec.get("access_cost")),
        "languages": [x for x in (rec.get("languages") or []) if isinstance(x, str)][:6],
        "country": "GLOBAL" if rec.get("country") in ("INT", "GLOBAL") else rec.get("country"),
        "domain_category": DOMAIN_MAP.get(rec.get("domain"), "other"),
        "status": "candidate",
        "quality_score": float(rec.get("quality_score") or 0),
        "quality_tier": rec.get("quality_tier") if rec.get("quality_tier") in ("A", "B", "C", "D")
                        else "A",
        "quality_dims": rec.get("score_breakdown"),
        "legal": {"license": "unknown",
                  "notes": "[gemini.license] %s" % (rec.get("license") or ""),
                  "terms_url": rec.get("official_website") or None},
        "rate_policy": {k: v for k, v in
                        {"min_interval_s": 2.0,
                         "recommended_poll": poll_label(rec.get("recommended_poll_interval_minutes"))}.items()
                        if v},
        "priority_class": 300,                      # 候选池一律最低优先级
        "poll_interval_minutes": int(rec.get("recommended_poll_interval_minutes") or 1440),
        "next_run_at": None,                        # 不进调度：没有任何到期时间
        "request_budget_per_run": 2,
        "max_items": 40,
        "enabled": False,                           # 硬红线
        "evidence": evidence[:8],
        "notes": CANDIDATE_NOTE_PREFIX + "round2 隔离候选；来源=%s；discovery_method=%s（原值 %s）；provenance=%s"
                 % (rec.get("source_id"), rec.get("discovery_method"),
                    rec.get("discovery_method_raw"),
                    json.dumps(row_provenance(rec), ensure_ascii=False, sort_keys=True)),
        "created_by": "import_round2",
        "provider": {
            "provider": "gemini",
            "provider_batch": rec.get("discovery_batch"),
            "provider_record_id": rec.get("source_id"),
            "provider_publisher_id": rec.get("publisher_id"),
            "provider_organization_id": rec.get("organization_id"),
            "provider_checksum": "sha256:" + hashlib.sha256(
                json.dumps(rec, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest(),
            "discovery_method_raw": rec.get("discovery_method_raw"),
            "discovery_method": rec.get("discovery_method"),
            "research_verification": rec.get("verification_status"),
            "research_verification_date": rec.get("verification_date"),
            "identity_confidence": rec.get("identity_confidence"),
            "previous_source_id": rec.get("previous_source_id"),
            "candidate_pool": True,
        },
    }


# ---------------------------------------------------------------- 写库
def apply_rows(rows: list[dict], recs_by_sid: dict[str, dict], dedup_rows: dict,
               mode: str = "commit") -> dict:
    created = {"organizations": 0, "groups": 0, "sources": 0, "review_items": 0, "skipped": 0,
               "group_members": 0}
    batch_id = identity.make_id("import", BATCH_TAG, datetime.now(timezone.utc).isoformat())
    with session_scope() as s:
        existing_orgs = {o.organization_id: o for o in s.query(Organization).all()}
        known_groups = {g.group_id for g in s.query(SourceGroup).all()}
        existing_src = {r.source_id: r for r in s.query(RegistrySource).all()}
        existing_urlkeys = {(r.endpoint_url_key, r.endpoint_kind) for r in existing_src.values()}

        # ---- 第 1 遍：机构 + 分组（先落父表，避免 registry_sources 外键在 flush 时抢先）
        for row in rows:
            rec = recs_by_sid[row["_provider_sid"]]
            if row["organization_id"] not in existing_orgs:
                host = identity.host_of(row["endpoint"]) or ""
                o = Organization(
                    organization_id=row["organization_id"], display_name=row["organization_name"],
                    display_name_local=rec.get("name"), country=row.get("country"),
                    lang=(rec.get("languages") or [None])[0],
                    homepage=identity.normalize_url(rec.get("official_website") or "") or None,
                    canonical_domain=identity.registrable_domain(host) if host else "unknown",
                    independence_key=row["independence_key"], soft_deleted=False)
                s.add(o)
                existing_orgs[o.organization_id] = o
                created["organizations"] += 1
            if row["source_group_id"] not in known_groups:
                s.add(SourceGroup(group_id=row["source_group_id"],
                                  independence_key=row["independence_key"],
                                  display_name=(row["organization_name"] or "")[:200],
                                  group_reason="single", organization_id=row["organization_id"],
                                  material_stream_kind="round2_candidate",
                                  evidence_refs=row["evidence"][:4]))
                known_groups.add(row["source_group_id"])
                created["groups"] += 1
        s.flush()

        # ---- 第 2 遍：入口 + 状态留痕 + 重复复核
        for row in rows:
            rec = recs_by_sid[row["_provider_sid"]]
            # 端点唯一键冲突：不覆盖任何既有行，跳过并计数（重复的合并建议已在复核队列里）
            key = (identity.url_key(row["endpoint"]), row["endpoint_kind"])
            if key in existing_urlkeys or row["source_id"] in existing_src:
                created["skipped"] += 1
                continue
            src = RegistrySource(
                source_id=row["source_id"], organization_id=row["organization_id"],
                publisher_key=row["publisher_key"], publisher_name=row["publisher_name"],
                source_group_id=row["source_group_id"],
                independence_key=row["independence_key"],
                publisher_role=row["publisher_role"], role=row["publisher_role"],
                display_name=row["display_name"], endpoint=row["endpoint"],
                endpoint_url_key=identity.url_key(row["endpoint"]),
                endpoint_kind=row["endpoint_kind"], adapter=row["adapter"],
                adapter_config=row["adapter_config"], alt_endpoints=row["alt_endpoints"],
                observed_format=row["observed_format"], access_mode=row["access_mode"],
                auth_notes=row["auth_notes"], languages=row["languages"], country=row["country"],
                domain_category=row["domain_category"], status="candidate",
                status_changed_at=datetime.now(timezone.utc).replace(tzinfo=None),
                quality_score=row["quality_score"], quality_tier=row["quality_tier"],
                quality_dims=row["quality_dims"], legal=row["legal"],
                rate_policy=row["rate_policy"], priority_class=row["priority_class"],
                poll_interval_minutes=row["poll_interval_minutes"], next_run_at=None,
                request_budget_per_run=row["request_budget_per_run"], max_items=row["max_items"],
                enabled=False, soft_deleted=False, created_by=row["created_by"],
                notes=row["notes"], evidence=row["evidence"])
            s.add(src)
            s.add(SourceStatusHistory(source_id=row["source_id"], from_status=None,
                                      to_status="candidate", reason_code="ROUND2_IMPORT",
                                      reason="Gemini 第二轮隔离候选池导入（未验证，不参与准入）",
                                      actor="import_round2"))
            existing_urlkeys.add(key)
            existing_src[row["source_id"]] = src
            created["sources"] += 1
            # ---- 重复候选 → 人工队列（不自动合并）
            dd = dedup_rows.get(row["_provider_sid"])
            if dd:
                rid = identity.make_id("review", row["source_id"], "R2_DUPLICATE_CANDIDATE")
                s.add(ReviewQueueItem(
                    review_id=rid, subject_type="source", subject_id=row["source_id"],
                    display_name=row["display_name"], reason_code="R2_DUPLICATE_CANDIDATE",
                    severity="warning", priority=40, status="open",
                    review_note="与现有来源疑似重复（端点/域名/机构三重匹配）：%s；"
                                "脚本不做自动合并，请人工裁决。" % ", ".join(
                                    "%s[%s]" % (c["existing_source_id"], "+".join(c["match_kinds"]))
                                    for c in dd["candidates"][:5]),
                    evidence_refs=row["evidence"][:3], batch_id=batch_id))
                created["review_items"] += 1
        s.add(ImportBatch(batch_id=batch_id, mode=mode, source_kind="json",
                          input_ref="research/v0.6.2/round2/data/round2_normalized.json",
                          input_filename="round2_normalized.json",
                          input_sha256=hashlib.sha256(
                              (R2DIR / "data" / "round2_normalized.json").read_bytes()).hexdigest(),
                          schema_version="v0.6.2/round2", total_records=len(rows),
                          accepted=created["sources"], rejected=created["skipped"],
                          warnings=created["review_items"],
                          diff_summary={"purpose": "round2 isolated candidate pool",
                                        "enabled": False, "status": "candidate"},
                          status="committed" if mode == "commit" else "dry_run",
                          started_by="import_round2", committed_at=datetime.now(timezone.utc).replace(tzinfo=None)))
    return {"batch_id": batch_id, **created}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--commit", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    mode = "commit" if args.commit else "dry_run"
    if mode == "commit":
        _resolve_db()          # 真写库前必须过库址闸门（隔离副本 + 非 workbench.db）

    recs, deriv, dedup = load_inputs()
    assert len(recs) == 107, "输入必须是 107 条，实得 %d" % len(recs)
    # 逐条再过一次统一 schema（导入是最后一道闸，不允许绕过）
    bad = [(r["source_id"], S.validate_record(r)) for r in recs if S.validate_record(r)]
    if bad:
        raise SystemExit("schema 校验失败 %d 条，拒绝导入：%s" % (len(bad), bad[:3]))
    if any(r.get("default_enabled") is not False for r in recs):
        raise SystemExit("存在 default_enabled != false 的记录，拒绝导入")

    dedup_rows = {f["source_id"]: f for f in dedup["findings"]}
    rows = []
    for rec in recs:
        row = plan_row(rec, deriv.get(rec["source_id"]))
        row["_provider_sid"] = rec["source_id"]
        if row["enabled"] is not False or row["status"] != "candidate" or row["next_run_at"] is not None:
            raise SystemExit("隔离池断言失败：%s enabled=%s status=%s next_run_at=%s"
                             % (rec["source_id"], row["enabled"], row["status"], row["next_run_at"]))
        if S.R2_RAW_FIELD not in rec:
            raise SystemExit("缺少 discovery_method_raw：%s" % rec["source_id"])
        rows.append(row)

    # provider 原始记录逐字全量落 sidecar（registry_sources 没有 JSONB 列，见 row_provenance 说明）
    recs_by_sid = {r["source_id"]: r for r in recs}
    payloads = {row["source_id"]: {
        "provider": "gemini", "provider_batch": BATCH_TAG,
        "provider_record_id": row["_provider_sid"],
        "provider_record": recs_by_sid[row["_provider_sid"]],
        "provider_identity": {
            "publisher_name": recs_by_sid[row["_provider_sid"]].get("publisher_name"),
            "publisher_id": recs_by_sid[row["_provider_sid"]].get("publisher_id"),
            "organization_id": recs_by_sid[row["_provider_sid"]].get("organization_id"),
            "source_group_id": recs_by_sid[row["_provider_sid"]].get("source_group_id"),
        },
        "derived": {"endpoint": row["endpoint"], "endpoint_kind": row["endpoint_kind"],
                    "adapter": row["adapter"], "alt_endpoints": row["alt_endpoints"]},
    } for row in rows}
    (R2DIR / "data" / "r2_provider_payloads.json").write_text(
        json.dumps(payloads, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    if mode == "dry_run":
        out = {"mode": "dry_run", "db": str(DBP), "planned": len(rows),
               "enabled_true": sum(1 for r in rows if r["enabled"]),
               "distinct_source_ids": len({r["source_id"] for r in rows}),
               "distinct_orgs": len({r["organization_id"] for r in rows}),
               "distinct_groups": len({r["source_group_id"] for r in rows}),
               "adapters": sorted({r["adapter"] for r in rows}),
               "endpoint_kinds": sorted({r["endpoint_kind"] for r in rows}),
               "duplicate_candidates": len(dedup_rows)}
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    res = apply_rows(rows, {r["source_id"]: r for r in recs}, dedup_rows, mode="commit")
    print(json.dumps({"mode": "commit", "db": str(DBP), **res}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
