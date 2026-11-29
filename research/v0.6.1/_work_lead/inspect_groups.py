"""细看关键失败组：json_api→html、403、robots、NXDOMAIN、USER_AGENT_REQUIRED。"""
import json
from pathlib import Path

V = Path(r"E:\Work\search\information-workbench\research\v0.6.1")
recs = [json.loads(l) for l in (V / "records/gemini_live_probe.jsonl")
        .read_text(encoding="utf-8").splitlines() if l.strip()]


def show(group, pred, limit=12):
    print("\n=== %s ===" % group)
    n = 0
    for r in recs:
        if not pred(r):
            continue
        n += 1
        if n > limit:
            continue
        req = r.get("request") or {}
        print("  %-38s %-4s %-9s %s" % (r["candidate_id"], req.get("status"),
                                        (r.get("detect") or {}).get("format"),
                                        (r["endpoint"] or "")[:78]))
    print("  total:", sum(1 for r in recs if pred(r)))


show("json_api 声明 → 实测 html", lambda r: r.get("endpoint_kind_expected") == "json_api"
     and (r.get("detect") or {}).get("format") == "html")
show("HTTP 403", lambda r: (r.get("request") or {}).get("status") == 403, 25)
show("robots 禁止", lambda r: r.get("policy_blocked") is True, 9)
show("DNS 失败", lambda r: (r.get("failure") or {}).get("stage") == "dns", 5)
show("USER_AGENT_REQUIRED 但失败", lambda r: (r.get("gemini") or {}).get("authentication")
     == "USER_AGENT_REQUIRED", 3)
show("入口可达但无条目", lambda r: r["levels"].get("endpoint_reachable")
     and not r["levels"].get("sample_obtained"), 14)
