"""
gemini_validate.py — Stage G：接收 Gemini 交付的 JSON/CSV 候选源，做独立校验。

能力（任务书 §10 逐条对应）：
  * Schema 校验（JSON Schema 2020-12）
  * 必填字段检查（schema 之外再检查语义必填：证据、发布机构、接入方式）
  * URL 格式检查（scheme/host/可解析性，可选真实探测）
  * 重复来源检查（规范化 URL、机构+名称）
  * 发布机构身份冲突检查（同名不同 org、同端点多机构、publisher 与 organization 不一致）
  * 接入方式检查（endpoint_kind 与实际响应格式是否匹配）
  * 核验状态一致性检查（status=verified 但无证据/无探测 = 不一致）
  * 批量验证任务生成（emit JSONL 任务清单，可直接喂给 probe）
  * 失败记录与人工审核清单（CSV + Markdown）
  * 核心来源候选排序（质量分 + 独立性 + 可采集性）
  * 可恢复 / 增量执行（状态文件 + 内容指纹）
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from .registry import (
    find_duplicate_endpoints,
    find_identity_conflicts,
    normalize_url,
    url_key,
)

REQUIRED_SEMANTIC = ("display_name", "organization_name", "publisher_name", "endpoint", "endpoint_kind")

CSV_COLUMNS = [
    "source_id", "organization_id", "publisher_id", "source_group_id", "independence_key",
    "display_name", "organization_name", "publisher_name", "country", "languages",
    "domain_category", "endpoint", "endpoint_kind", "observed_format", "access_mode",
    "status", "robots_status", "probe_http_status", "probe_sample_obtained",
    "probe_sample_parsed", "probe_text_chars", "probe_date_available", "quality_score",
    "quality_tier", "needs_manual_review", "evidence_urls", "notes",
]


@dataclass
class Issue:
    severity: str          # error | warning | info
    code: str
    candidate_id: str
    message: str
    field: str | None = None


@dataclass
class ValidationOutcome:
    issues: list[Issue] = field(default_factory=list)
    records: list[dict] = field(default_factory=list)
    probe_tasks: list[dict] = field(default_factory=list)
    duplicates: list[dict] = field(default_factory=list)
    identity_conflicts: list[dict] = field(default_factory=list)
    ranked: list[dict] = field(default_factory=list)


def load_input(path: str | Path) -> list[dict]:
    p = Path(path)
    text = p.read_text(encoding="utf-8-sig")
    if p.suffix.lower() == ".csv":
        rows = list(csv.DictReader(text.splitlines()))
        out = []
        for r in rows:
            rec = {k: (v if v not in ("", None) else None) for k, v in r.items()}
            if rec.get("languages"):
                rec["languages"] = [x.strip() for x in str(rec["languages"]).split(";") if x.strip()]
            if rec.get("evidence_urls"):
                rec["evidence_urls"] = [x.strip() for x in str(rec["evidence_urls"]).split(";") if x.strip()]
            out.append(rec)
        return out
    data = json.loads(text)
    if isinstance(data, dict):
        for key in ("sources", "records", "items", "data"):
            if key in data and isinstance(data[key], list):
                return data[key]
        return [data]
    return data


def _fingerprint(rec: dict) -> str:
    key = "|".join(str(rec.get(k) or "") for k in ("endpoint", "display_name", "publisher_name"))
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def validate_records(records: list[dict], schema_path: str | Path | None = None,
                     prev_state: dict | None = None) -> ValidationOutcome:
    out = ValidationOutcome(records=records)
    prev = (prev_state or {}).get("validated", {})

    # ---- 1. Schema ----
    if schema_path and Path(schema_path).exists():
        import jsonschema
        schema = json.loads(Path(schema_path).read_text(encoding="utf-8"))
        # schema 描述整个注册表，这里逐条校验 $defs/source
        source_schema = {"$schema": schema.get("$schema"), "$ref": "#/$defs/source",
                         "$defs": schema.get("$defs", {})}
        validator = jsonschema.Draft202012Validator(source_schema)
        for rec in records:
            cid = rec.get("source_id") or rec.get("candidate_id") or "?"
            for err in sorted(validator.iter_errors(rec), key=lambda e: list(e.path)):
                out.issues.append(Issue("error", "SCHEMA", cid,
                                        "%s: %s" % ("/".join(str(p) for p in err.path) or "<root>",
                                                    err.message)))

    for rec in records:
        cid = rec.get("source_id") or rec.get("candidate_id") or rec.get("display_name") or "?"

        # ---- 2. 语义必填 ----
        for f in REQUIRED_SEMANTIC:
            if not rec.get(f):
                out.issues.append(Issue("error", "MISSING_FIELD", cid, "缺少必填字段 %s" % f, f))

        # ---- 3. URL 格式 ----
        ep = rec.get("endpoint") or ""
        parts = urlsplit(ep)
        if ep:
            if parts.scheme not in ("http", "https"):
                out.issues.append(Issue("error", "URL_SCHEME", cid, "endpoint 非 http(s): %s" % ep, "endpoint"))
            if not parts.hostname:
                out.issues.append(Issue("error", "URL_HOST", cid, "endpoint 缺少主机名", "endpoint"))
            elif not re.match(r"^[a-z0-9.\-]+$", parts.hostname.lower()) and "." not in parts.hostname:
                out.issues.append(Issue("warning", "URL_HOST", cid,
                                        "主机名可疑：%s" % parts.hostname, "endpoint"))
            if parts.hostname and re.match(r"^\d+\.\d+\.\d+\.\d+$", parts.hostname):
                out.issues.append(Issue("warning", "URL_IP_LITERAL", cid,
                                        "使用 IP 直连，可能是镜像或临时入口", "endpoint"))
            if " " in ep:
                out.issues.append(Issue("error", "URL_SPACE", cid, "endpoint 含空格（未编码）", "endpoint"))
        ev = rec.get("evidence") or rec.get("evidence_urls") or []
        if not ev and rec.get("status") in ("verified", "active"):
            out.issues.append(Issue("error", "NO_EVIDENCE", cid,
                                    "status=%s 但没有任何证据链接" % rec.get("status"), "evidence"))
        for u in ev:
            if not isinstance(u, str) or not u.startswith(("http://", "https://")):
                out.issues.append(Issue("warning", "EVIDENCE_FORMAT", cid,
                                        "证据链接格式可疑：%s" % u, "evidence"))

        # ---- 4. 接入方式一致性 ----
        kind = rec.get("endpoint_kind")
        obs = rec.get("observed_format")
        if kind and obs and obs not in ("not_probed", "unknown", None):
            compat = {
                "rss": {"rss", "rdf"}, "atom": {"atom"}, "xml_api": {"xml_other", "atom", "rss"},
                "json_api": {"json"}, "open_data": {"csv", "json", "xml_other", "text"},
                "html_list": {"html"}, "html_detail": {"html"}, "pdf_doc": {"pdf"},
                "sitemap": {"xml_other", "text", "html"}, "js_render": {"html"},
                "calendar": {"html", "json"}, "email": {"html", "text"},
                "manual_only": {"html", "text", "json", "rss", "atom", "xml_other", "csv", "pdf"},
            }
            if obs not in compat.get(kind, set()):
                if obs in ("empty", "unknown", "not_probed"):
                    # 没取到内容 → 无法验证接入声明，只提示
                    out.issues.append(Issue("warning", "KIND_UNVERIFIED", cid,
                                            "声明 endpoint_kind=%s 但实测格式=%s，无法验证" % (kind, obs),
                                            "endpoint_kind"))
                else:
                    sev = "error" if kind in ("rss", "atom", "json_api", "pdf_doc") else "warning"
                    out.issues.append(Issue(sev, "KIND_FORMAT_MISMATCH", cid,
                                            "声明 endpoint_kind=%s 但实测格式=%s" % (kind, obs), "endpoint_kind"))
        if kind == "manual_only" and rec.get("access_mode") != "manual":
            out.issues.append(Issue("warning", "MANUAL_ACCESS_MODE", cid,
                                    "manual_only 来源建议 access_mode=manual", "access_mode"))

        # ---- 5. 核验状态一致性 ----
        probe = rec.get("probe") or {}
        ver = rec.get("verification") or {}
        st = rec.get("status")
        if st in ("verified", "active"):
            if probe.get("sample_parsed") is not True and ver.get("method") not in ("manual_browse", "official_doc_only"):
                out.issues.append(Issue("warning", "STATUS_UNSUPPORTED", cid,
                                        "status=%s 但 probe.sample_parsed 不为 true，且无人工核验记录" % st,
                                        "status"))
            if ver.get("method") in (None, "unverified"):
                out.issues.append(Issue("error", "STATUS_NO_METHOD", cid,
                                        "status=%s 但 verification.method 缺失" % st, "verification"))
        if probe.get("lts_stable") is True:
            out.issues.append(Issue("warning", "LTS_OVERCLAIM", cid,
                                    "probe.lts_stable=true：单次探测不足以证明长期稳定，须有 ≥2 次跨日探测证据",
                                    "probe.lts_stable"))

        # ---- 6. 身份一致性 ----
        indep = rec.get("independence_key")
        org = rec.get("organization_id")
        if indep and org and indep not in (org, rec.get("source_group_id")):
            out.issues.append(Issue("info", "INDEPENDENCE_CUSTOM", cid,
                                    "independence_key 与 organization_id/source_group_id 都不同，须人工确认归并理由",
                                    "independence_key"))
        gr = rec.get("group_reason")
        if rec.get("source_group_id") and org and rec["source_group_id"] != rec.get("source_id") \
                and not gr:
            out.issues.append(Issue("warning", "GROUP_REASON_MISSING", cid,
                                    "source_group_id 与 source_id 不同但缺少 group_reason", "group_reason"))

        # ---- 7. 增量/恢复：内容指纹 ----
        fp = _fingerprint(rec)
        rec["_fingerprint"] = fp
        prev_fp = (prev.get(cid) or {}).get("fingerprint")
        if prev_fp and prev_fp == fp:
            out.issues.append(Issue("info", "UNCHANGED", cid, "与上次校验内容一致，可跳过重测"))

        # ---- 8. 生成探测任务 ----
        if rec.get("endpoint") and kind not in ("manual_only",):
            if prev_fp != fp:
                out.probe_tasks.append({
                    "candidate_id": cid,
                    "display_name": rec.get("display_name"),
                    "organization": rec.get("organization_name") or rec.get("publisher_name"),
                    "publisher": rec.get("publisher_name"),
                    "country": rec.get("country") or "",
                    "domain_category": rec.get("domain_category") or "other",
                    "endpoint": rec.get("endpoint"),
                    "endpoint_kind": kind,
                    "languages": rec.get("languages") or [],
                    "access_note": rec.get("auth_notes") or "",
                    "evidence_urls": rec.get("evidence") or rec.get("evidence_urls") or [],
                })

    # ---- 9. 重复与身份冲突（跨记录）----
    ep_map: dict[str, list[str]] = {}
    name_map: dict[str, list[str]] = {}
    for rec in records:
        cid = rec.get("source_id") or rec.get("candidate_id")
        k = url_key(rec.get("endpoint") or "")
        if k:
            ep_map.setdefault(k, []).append(cid)
        nm = (rec.get("organization_name") or rec.get("publisher_name") or "").strip().lower()
        if nm:
            name_map.setdefault(nm, []).append(cid)
    for k, ids in ep_map.items():
        if len(set(ids)) > 1:
            out.duplicates.append({"rule": "same_endpoint", "url_key": k, "source_ids": sorted(set(ids))})
            for cid in ids:
                out.issues.append(Issue("error", "DUPLICATE_ENDPOINT", cid,
                                        "同一入口出现在多条记录：%s" % ", ".join(sorted(set(ids))), "endpoint"))
    org_to_pub: dict[str, set] = {}
    for rec in records:
        cid = rec.get("source_id") or rec.get("candidate_id")
        o = rec.get("organization_id")
        p = rec.get("publisher_id")
        if o and p:
            org_to_pub.setdefault(o, set()).add(p)
        if o and not p:
            out.issues.append(Issue("error", "PUBLISHER_MISSING", cid, "有 organization_id 但无 publisher_id",
                                    "publisher_id"))
    for o, pubs in org_to_pub.items():
        if len(pubs) > 3:
            out.issues.append(Issue("warning", "ORG_MANY_PUBLISHERS", o,
                                    "同一机构下有 %d 个 publisher，确认是否为母子公司而非镜像" % len(pubs),
                                    "publisher_id"))
    for n, ids in name_map.items():
        if len(set(ids)) > 1 and n:
            out.identity_conflicts.append({"rule": "same_name", "name": n, "source_ids": sorted(set(ids))})

    # ---- 10. 核心来源候选排序 ----
    def rank_key(rec: dict) -> float:
        q = ((rec.get("quality") or {}).get("score") or 0) / 100.0
        probe = rec.get("probe") or {}
        cap = 0.0
        cap += 0.4 if probe.get("sample_parsed") else 0.0
        cap += 0.2 if probe.get("sample_obtained") else 0.0
        cap += 0.2 if probe.get("endpoint_reachable") else 0.0
        cap += 0.2 if probe.get("date_available") else 0.0
        st_bonus = {"active": 0.1, "verified": 0.08, "probed": 0.03}.get(rec.get("status") or "", 0.0)
        return round(0.55 * q + 0.35 * cap + st_bonus, 4)

    ranked = sorted(records, key=rank_key, reverse=True)
    out.ranked = [{
        "rank": i + 1,
        "source_id": r.get("source_id") or r.get("candidate_id"),
        "display_name": r.get("display_name"),
        "organization_name": r.get("organization_name"),
        "score": rank_key(r),
        "domain_category": r.get("domain_category"),
        "access_mode": r.get("access_mode"),
    } for i, r in enumerate(ranked)]
    return out


def validate_file(schema_path: str | Path, data_path: str | Path,
                  resume_state: str | Path | None = None,
                  out_dir: str | Path = "records/gemini_validation") -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    state: dict = {}
    if resume_state and Path(resume_state).exists():
        state = json.loads(Path(resume_state).read_text(encoding="utf-8"))

    records = load_input(data_path)
    outcome = validate_records(records, schema_path, state)

    now = datetime.now(timezone.utc).isoformat()
    errors = [i for i in outcome.issues if i.severity == "error"]
    warnings = [i for i in outcome.issues if i.severity == "warning"]
    infos = [i for i in outcome.issues if i.severity == "info"]

    summary = {
        "input": str(data_path),
        "schema": str(schema_path),
        "validated_at": now,
        "records": len(records),
        "errors": len(errors),
        "warnings": len(warnings),
        "infos": len(infos),
        "duplicate_groups": len(outcome.duplicates),
        "identity_conflict_groups": len(outcome.identity_conflicts),
        "probe_tasks": len(outcome.probe_tasks),
        "manual_review": sum(1 for i in outcome.issues if i.severity in ("error", "warning")),
    }

    (out_dir / "validation_issues.jsonl").write_text(
        "\n".join(json.dumps({"severity": i.severity, "code": i.code, "candidate_id": i.candidate_id,
                              "field": i.field, "message": i.message}, ensure_ascii=False)
                  for i in outcome.issues), encoding="utf-8")

    (out_dir / "probe_tasks.jsonl").write_text(
        "\n".join(json.dumps(t, ensure_ascii=False) for t in outcome.probe_tasks), encoding="utf-8")

    with open(out_dir / "manual_review.csv", "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["severity", "code", "candidate_id", "field", "message", "review_result", "reviewer", "reviewed_at"])
        for i in outcome.issues:
            if i.severity in ("error", "warning"):
                w.writerow([i.severity, i.code, i.candidate_id, i.field or "", i.message, "", "", ""])

    with open(out_dir / "ranked_core_sources.csv", "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(outcome.ranked[0].keys()) if outcome.ranked else ["rank"])
        w.writeheader()
        for r in outcome.ranked:
            w.writerow(r)

    # 状态文件：记录每条记录的指纹，用于下次增量
    new_state = {"updated_at": now, "validated": {
        (r.get("source_id") or r.get("candidate_id")): {
            "fingerprint": r.get("_fingerprint"),
            "issues": sum(1 for i in outcome.issues if i.candidate_id == (r.get("source_id") or r.get("candidate_id"))),
        } for r in records
    }}
    if resume_state:
        Path(resume_state).parent.mkdir(parents=True, exist_ok=True)
        Path(resume_state).write_text(json.dumps(new_state, ensure_ascii=False, indent=2), encoding="utf-8")

    sanitized = []
    for r in outcome.records:
        r2 = {k: v for k, v in r.items() if k != "_fingerprint"}
        sanitized.append(r2)
    (out_dir / "records_normalized.json").write_text(
        json.dumps(sanitized, ensure_ascii=False, indent=2), encoding="utf-8")

    (out_dir / "SUMMARY.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"summary": summary, "issues": [{"severity": i.severity, "code": i.code,
                                            "candidate_id": i.candidate_id, "message": i.message}
                                           for i in outcome.issues[:200]],
            "probe_tasks": outcome.probe_tasks, "ranked": outcome.ranked}
