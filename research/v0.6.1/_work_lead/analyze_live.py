"""Stage C 结果分析：按领域/接入方式/认证要求/失败原因聚合，并单独看 45 个核心候选。"""
import json
from collections import Counter, defaultdict
from pathlib import Path

V = Path(r"E:\Work\search\information-workbench\research\v0.6.1")
recs = [json.loads(l) for l in (V / "records/gemini_live_probe.jsonl")
        .read_text(encoding="utf-8").splitlines() if l.strip()]
print("records:", len(recs))

lv = ("official_entry_reachable", "endpoint_reachable", "sample_obtained", "sample_parsed")
print("\n== 五级总览 ==")
for k in lv:
    n = sum(1 for r in recs if (r.get("levels") or {}).get(k))
    print("  %-26s %3d / %d = %.1f%%" % (k, n, len(recs), 100.0 * n / len(recs)))

print("\n== 失败阶段（含 401/403 细分）==")
c = Counter()
for r in recs:
    f = r.get("failure") or {}
    if f.get("stage"):
        c["%s/%s" % (f["stage"], f.get("reason"))] += 1
for k, v in c.most_common(20):
    print("  %-46s %d" % (k, v))

print("\n== 按 Gemini 认证要求 × 是否可解析 ==")
by_auth = defaultdict(lambda: {"n": 0, "parsed": 0, "obtained": 0, "2xx": 0})
for r in recs:
    g = r.get("gemini") or {}
    a = str(g.get("authentication"))
    b = by_auth[a]
    b["n"] += 1
    b["parsed"] += 1 if r["levels"].get("sample_parsed") else 0
    b["obtained"] += 1 if r["levels"].get("sample_obtained") else 0
    b["2xx"] += 1 if r["levels"].get("endpoint_reachable") else 0
for a, b in sorted(by_auth.items(), key=lambda x: -x[1]["n"]):
    print("  %-28s n=%-3d 2xx=%-3d L3=%-3d L4=%-3d (%.0f%%)" % (
        a, b["n"], b["2xx"], b["obtained"], b["parsed"], 100.0 * b["parsed"] / b["n"]))

print("\n== 按领域 ==")
by_dom = defaultdict(lambda: {"n": 0, "parsed": 0, "2xx": 0})
for r in recs:
    d = (r.get("gemini") or {}).get("domain") or "?"
    by_dom[d]["n"] += 1
    by_dom[d]["parsed"] += 1 if r["levels"].get("sample_parsed") else 0
    by_dom[d]["2xx"] += 1 if r["levels"].get("endpoint_reachable") else 0
for d, b in sorted(by_dom.items(), key=lambda x: -x[1]["n"]):
    print("  %-16s n=%-3d 2xx=%-3d L4=%-3d (%.0f%%)" % (
        d, b["n"], b["2xx"], b["parsed"], 100.0 * b["parsed"] / b["n"]))

print("\n== 按实测格式 ==")
print(" ", dict(Counter((r.get("detect") or {}).get("format") for r in recs).most_common()))

print("\n== 声明格式 vs 实测格式（前 12 类组合）==")
pairs = Counter("%s→%s" % (r.get("endpoint_kind_expected"), (r.get("detect") or {}).get("format"))
                for r in recs)
print(" ", dict(pairs.most_common(12)))

print("\n== 45 个默认启用候选中：真实通过情况 ==")
core = [r for r in recs if (r.get("gemini") or {}).get("default_enabled") is True]
print("  core n=", len(core))
ok = [r for r in core if r["levels"].get("sample_parsed")]
mid = [r for r in core if r["levels"].get("sample_obtained") and not r["levels"].get("sample_parsed")]
bad = [r for r in core if not r["levels"].get("sample_obtained")]
print("  L4 通过 %d / L3 仅获取 %d / 未获取 %d" % (len(ok), len(mid), len(bad)))
for label, group in (("PASS", ok), ("PARTIAL", mid), ("FAIL", bad)):
    print("  --%s--" % label)
    for r in group:
        g = r.get("gemini") or {}
        print("    %-40s %-6s %-22s %s" % (
            r["candidate_id"], (r.get("request") or {}).get("status"),
            (r.get("detect") or {}).get("format"),
            ((r.get("failure") or {}).get("reason") or "")[:40]))
