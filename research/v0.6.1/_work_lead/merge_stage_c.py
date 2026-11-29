"""合并首轮探测与端点修正结果，给出 Stage C 最终口径；并生成准入所需的逐源状态表。"""
import json
from collections import Counter
from pathlib import Path

V = Path(r"E:\Work\search\information-workbench\research\v0.6.1")
first = {json.loads(l)["candidate_id"]: json.loads(l)
         for l in (V / "records/gemini_live_probe.jsonl").read_text(encoding="utf-8").splitlines()
         if l.strip()}
retry = [json.loads(l) for l in (V / "records/gemini_retry_probe.jsonl")
         .read_text(encoding="utf-8").splitlines() if l.strip()]

# 每个源挑"最好"的一次修正结果（L4 > L3 > 其它）
best: dict[str, dict] = {}
for r in retry:
    sid = (r.get("resolve") or {}).get("source_id")
    if not sid:
        continue
    lv = r.get("levels") or {}
    score = (2 if lv.get("sample_parsed") else 1 if lv.get("sample_obtained") else 0)
    if sid not in best or score > best[sid][0]:
        best[sid] = (score, r)

final = {}
for sid, r in first.items():
    lv = dict(r.get("levels") or {})
    row = {"source_id": sid,
           "endpoint": r.get("endpoint"),
           "endpoint_kind_declared": r.get("endpoint_kind_expected"),
           "observed_format": (r.get("detect") or {}).get("format"),
           "http_status": (r.get("request") or {}).get("status"),
           "levels": lv,
           "failure": r.get("failure"),
           "parse": r.get("parse"),
           "gemini": r.get("gemini"),
           "resolved_endpoint": None,
           "resolved_rule": None}
    if not lv.get("sample_obtained") and sid in best:
        score, rr = best[sid]
        if score > 0:
            row["levels"] = dict(rr.get("levels") or {})
            row["resolved_endpoint"] = rr.get("endpoint")
            row["resolved_rule"] = (rr.get("resolve") or {}).get("rule")
            row["observed_format"] = (rr.get("detect") or {}).get("format")
            row["http_status"] = (rr.get("request") or {}).get("status")
            row["failure"] = None
    final[sid] = row

n = len(final)
print("sources:", n)
for k in ("official_entry_reachable", "endpoint_reachable", "sample_obtained", "sample_parsed"):
    c = sum(1 for r in final.values() if r["levels"].get(k))
    print("  %-26s %3d / %d = %.1f%%" % (k, c, n, 100.0 * c / n))
resolved = sum(1 for r in final.values() if r["resolved_endpoint"])
print("  resolved_endpoint_used    %3d" % resolved)

print("\n== 失败原因（最终口径）==")
c = Counter()
for r in final.values():
    f = r.get("failure") or {}
    if f.get("stage"):
        c["%s/%s" % (f["stage"], f.get("reason"))] += 1
for k, v in c.most_common(12):
    print("  %-44s %d" % (k, v))

print("\n== 准入分类（供 Stage F）==")
cls = Counter()
for r in final.values():
    lv = r["levels"]
    g = r.get("gemini") or {}
    auth = str(g.get("authentication"))
    if lv.get("sample_parsed") and auth in ("NONE", "USER_AGENT_REQUIRED", "API_KEY_OPTIONAL"):
        k = "A_core_candidate"
    elif lv.get("sample_parsed"):
        k = "B_needs_credential_setup"
    elif lv.get("sample_obtained"):
        k = "C_adapter_needed"
    elif (r.get("failure") or {}).get("stage") == "policy":
        k = "F_robots_blocked"
    elif auth not in ("NONE",):
        k = "D_credential_or_login"
    else:
        k = "E_unavailable"
    cls[k] += 1
    r["admission_class"] = k
for k, v in sorted(cls.items()):
    print("  %-28s %d" % (k, v))

core = [r for r in final.values() if (r.get("gemini") or {}).get("default_enabled")]
print("\n== 45 核心候选最终结果 ==")
cc = Counter()
for r in core:
    cc[r["admission_class"]] += 1
print("  ", dict(cc))
print("  L4:", sum(1 for r in core if r["levels"].get("sample_parsed")))

(V / "records" / "stage_c_final.json").write_text(
    json.dumps({"generated_at": "2026-11-29", "sources": final,
                "totals": {"sources": n,
                           "parsed": sum(1 for r in final.values() if r["levels"].get("sample_parsed")),
                           "obtained": sum(1 for r in final.values() if r["levels"].get("sample_obtained")),
                           "endpoint_reachable": sum(1 for r in final.values()
                                                    if r["levels"].get("endpoint_reachable")),
                           "entry_reachable": sum(1 for r in final.values()
                                                 if r["levels"].get("official_entry_reachable")),
                           "resolved_endpoints": resolved}},
                ensure_ascii=False, indent=2), encoding="utf-8")

# 准入明细 CSV
import csv  # noqa: E402
with open(V / "records" / "admission_candidates.csv", "w", encoding="utf-8-sig", newline="") as fh:
    w = csv.writer(fh)
    w.writerow(["source_id", "admission_class", "domain", "name", "endpoint", "resolved_endpoint",
                "observed_format", "http_status", "L3", "L4", "auth", "quality_tier",
                "default_enabled", "failure_reason"])
    for r in sorted(final.values(), key=lambda x: (x["admission_class"], x["source_id"])):
        g = r.get("gemini") or {}
        w.writerow([r["source_id"], r["admission_class"], g.get("domain"),
                    g.get("source_type"), r["endpoint"], r["resolved_endpoint"] or "",
                    r["observed_format"], r["http_status"], r["levels"].get("sample_obtained"),
                    r["levels"].get("sample_parsed"), g.get("authentication"),
                    g.get("quality_tier"), g.get("default_enabled"),
                    (r.get("failure") or {}).get("reason") or ""])
print("\nwritten: records/stage_c_final.json, records/admission_candidates.csv")
