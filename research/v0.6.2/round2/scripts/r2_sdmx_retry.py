"""
r2_sdmx_retry.py —— SDMX 数据查询的**一次**补救尝试（只发 1 个请求）。

背景：`r2_sample.py` 的 SDMX 数据查询
`…/data/OECD.STI.PIE,DSD_TIVA_MAINLV%40DF_MAINLV,1.2/all?…` 被服务端以 HTTP 500 拒绝。
OECD 的 NSI 实现与 SDMX REST 规范在"全维度通配"的写法上不完全一致（规范写 `all`，
实际实现常用 `/.`），所以补做一次 `/.` 写法的尝试，并把结果如实并回
`r2_sample_results.json` —— 成功就给六要素样本；失败就把 500/404 写进
`semantic_check` 并把六项全部标 False，绝不用"结构消息"冒充统计观测。

预算：本脚本只发 1 个请求（该源累计 3 次，正好触及单源上限），台账照记。
"""
from __future__ import annotations

import json
import sys

import r2_common as C
import r2_sample as S

SID = "src_r2_global_oecd_tiva"


def main() -> int:
    budget = C.Budget()
    url = ("https://sdmx.oecd.org/public/rest/v1/data/"
           "OECD.STI.PIE,DSD_TIVA_MAINLV@DF_MAINLV,1.2/."
           "?startPeriod=2026&format=jsondata&firstNObservations=1")
    r = C.probe(url, source_id=SID, purpose="sample_sdmx_data_retry", budget=budget,
                accept="application/vnd.sdmx.data+json;version=2.0.0",
                save_as="samples/oecd_tiva_data_retry.json", phase="sample", timeout=60)
    parsed = S.extract_sdmx(r["text"]) if r["ok"] else {
        "entries": 0, "observations": [], "date_available": False,
        "parse_error": "HTTP %s %s" % (r["http_status"], (r.get("error") or "")),
        "semantic_check": {k: False for k in ("value_present", "unit_present",
                                              "stat_period_present", "published_present",
                                              "revision_status_present", "attribution_present")},
    }
    if not parsed.get("semantic_check"):
        parsed["semantic_check"] = {k: False for k in ("value_present", "unit_present",
                                                       "stat_period_present", "published_present",
                                                       "revision_status_present",
                                                       "attribution_present")}

    doc = C.load_json(C.DATA / "r2_sample_results.json")
    for s in doc["samples"]:
        if s["mechanism"] != "sdmx_statistics":
            continue
        s["extra"]["data_attempts"] = (s["extra"].get("data_attempts") or []) + [{
            "url": url, "status": r["http_status"], "mime": r["mime"], "bytes": r["bytes"],
            "syntax": "key=/.（OECD NSI 实现的全维度通配写法）",
            "body_head": (r["text"] or "")[:200]}]
        s["extra"]["semantic_check"] = parsed["semantic_check"]
        if parsed["entries"]:
            s["sample"]["entries"] = parsed["entries"]
            s["sample"]["date_available"] = parsed["date_available"]
            s["sample"]["items"] = parsed["observations"][:3]
            s["sample"]["parse_error"] = None
            s["verification_status_after"] = "SAMPLE_VALIDATED"
        else:
            s["sample"]["parse_error"] = parsed.get("parse_error")
            s["verification_status_after"] = "ENDPOINT_REACHABLE"   # 结构可访问，数据未取到
    doc["ledger_cumulative"] = C.ledger_totals()
    doc["summary"]["with_entries"] = sum(1 for x in doc["samples"]
                                         if (x["sample"].get("entries") or 0) > 0)
    doc["summary"]["date_available"] = sum(1 for x in doc["samples"]
                                           if x["sample"].get("date_available"))
    doc["summary"]["sample_validated"] = sum(1 for x in doc["samples"]
                                             if x["verification_status_after"] == "SAMPLE_VALIDATED")
    C.dump_json(C.DATA / "r2_sample_results.json", doc)
    print("[sdmx-retry] http=%s entries=%s semantic=%s"
          % (r["http_status"], parsed["entries"], json.dumps(parsed["semantic_check"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
