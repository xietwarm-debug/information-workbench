"""
run_drift_experiment.py — Deliverable 4：用 local_server 的 drift 模式做**真实**（本地 HTTP）
的漂移/失败检测实验，量化"检测延迟（tick）"与"稳定源上的误报率"。

设计
----
* 48 个源：40 个全程稳定 + 8 个在第 K=10 个 tick 注入漂移（每种形态 1~2 个）。
* 基线：前 8 个 tick（稳定期）的观测统计；检测器只看"状态 + 内容形态特征"，不看真值。
* 检测器规则（阈值全部写在 RULES 里，报告 §6 会逐条引用）：
    R1 形态变化   ：基线是 feed（XML 根 rss/feed），现在不是 → 立即（1 tick）
    R2 条目塌陷   ：item_count==0 且基线中位数 ≥ 5，连续 2 tick
    R3 日期字段消失：items>0 且带日期条目占比 < 0.20，基线 ≥ 0.90，连续 2 tick
    R4 正文长度突变：|len/基线 - 1| > 0.50，连续 2 tick
    R5 错误连击   ：连续 3 次 4xx 或连续 2 次 5xx
* 误报：任何规则在 40 个稳定源上被触发 → 计一次误报。

用法
----
    python run_drift_experiment.py --out out
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from local_server import LocalServerCluster  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DEFAULT = os.path.join(HERE, "out")
REC_DEFAULT = os.path.join(HERE, "records")

N_STABLE = 40
N_DRIFT = 8
INJECT_AT_TICK = 10
N_TICKS = 24
BASELINE_TICKS = 8

# 注入的漂移/故障类型（每个 drift 源一个）
DRIFT_PLAN = {
    N_STABLE + 0: "shape_html",
    N_STABLE + 1: "collapse",
    N_STABLE + 2: "nodate",
    N_STABLE + 3: "bodyshift",
    N_STABLE + 4: "truncated",
    N_STABLE + 5: "garbage",
    N_STABLE + 6: "streak_503",
    N_STABLE + 7: "streak_429",
}

RULES = {
    "R1_shape_change": "基线 XML 根为 rss/feed，当前不是 → 立即标记（1 tick）",
    "R2_item_collapse": "item_count==0 且基线中位数>=5 → 连续 2 tick 标记",
    "R3_date_lost": "items>0 且带日期占比<0.20（基线>=0.90）→ 连续 2 tick 标记",
    "R4_body_shift": "|body_len/基线-1|>0.50 → 连续 2 tick 标记",
    "R5_error_streak": "连续 3 次 4xx 或连续 2 次 5xx → 立即标记",
    "R6_xml_broken": "基线 XML 可解析、当前解析失败（截断/畸形）→ 立即标记（1 tick）",
}

_ITEM_RE = re.compile(r"<item\b[^>]*>(.*?)</item>", re.S)
_DATE_RE = re.compile(r"<(pubDate|dc:date|published|updated)\b", re.I)
_ROOT_RE = re.compile(r"<\s*(rss|feed|rdf:RDF)\b", re.I)


def observe(url: str, session) -> dict:
    """一次真实取回 + 纯本地特征抽取。"""
    t0 = time.monotonic()
    try:
        r = session.get(url, timeout=5)
        body = r.content
        status = r.status_code
        ctype = r.headers.get("content-type", "")
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "status": None, "error": str(exc)[:200], "ctype": "",
                "bytes": 0, "is_feed": None, "items": None, "date_ratio": None,
                "elapsed_ms": int((time.monotonic() - t0) * 1000)}
    text = body.decode("utf-8", "replace")
    items = _ITEM_RE.findall(text) if "<item" in text else []
    n_items = len(items)
    if n_items == 0:
        # Atom 支持
        items = re.findall(r"<entry\b[^>]*>(.*?)</entry>", text, re.S)
        n_items = len(items)
    dated = sum(1 for it in items if _DATE_RE.search(it))
    xml_ok = None
    if body[:5].lstrip().startswith(b"<?xml") or text.lstrip().startswith("<"):
        try:
            import xml.etree.ElementTree as ET
            ET.fromstring(text)
            xml_ok = True
        except Exception:  # noqa: BLE001 - 解析失败本身就是信号
            xml_ok = False
    return {
        "ok": r.ok,
        "status": status,
        "ctype": ctype,
        "bytes": len(body),
        "is_feed": bool(_ROOT_RE.search(text[:400])),
        "items": n_items,
        "date_ratio": (dated / n_items) if n_items else (0.0 if n_items == 0 else None),
        "dated": dated,
        "xml_ok": xml_ok,
        "elapsed_ms": int((time.monotonic() - t0) * 1000),
    }


class Detector:
    """有状态检测器：先学基线，再按 RULES 打标。所有判断只依赖本类的观测历史。"""

    def __init__(self, baseline_ticks: int = BASELINE_TICKS):
        self.baseline_ticks = baseline_ticks
        self.hist: list[dict] = []
        self.flags: list[dict] = []
        self.err_streak_4xx = 0
        self.err_streak_5xx = 0
        self.collapse_streak = 0
        self.date_streak = 0
        self.len_streak = 0
        self.baseline: dict | None = None
        self.frozen = False

    def _learn(self) -> None:
        rows = [h for h in self.hist if h.get("ok") and h.get("status") == 200]
        if len(rows) < 3:
            return
        lens = sorted(r["bytes"] for r in rows)
        self.baseline = {
            "items": statistics.median([r["items"] for r in rows]),
            "date_ratio": statistics.median([r["date_ratio"] for r in rows if r["items"]] or [1.0]),
            "bytes": statistics.median(lens),
            "is_feed": all(r["is_feed"] for r in rows),
            "xml_ok": all(bool(r.get("xml_ok")) for r in rows),
        }
        self.frozen = True

    def push(self, tick: int, obs: dict) -> list[str]:
        fired: list[str] = []
        self.hist.append(obs)
        if not self.frozen and len(self.hist) >= self.baseline_ticks:
            self._learn()
        st = obs.get("status")
        # R5 错误连击（与基线无关，随时可用）
        if isinstance(st, int) and 400 <= st < 500:
            self.err_streak_4xx += 1
        else:
            self.err_streak_4xx = 0
        if isinstance(st, int) and 500 <= st < 600:
            self.err_streak_5xx += 1
        else:
            self.err_streak_5xx = 0
        if self.err_streak_4xx >= 3 or self.err_streak_5xx >= 2:
            fired.append("R5_error_streak")
        if not self.baseline:
            if fired:
                self.flags.append({"tick": tick, "rules": fired})
            return fired
        b = self.baseline
        # R6 XML 良构性（截断/畸形）
        if b.get("xml_ok", True) and obs.get("xml_ok") is False:
            fired.append("R6_xml_broken")
        # R1 形态变化
        if b["is_feed"] and obs.get("ok") and obs.get("is_feed") is False:
            fired.append("R1_shape_change")
        # R2 条目塌陷
        if obs.get("ok") and obs.get("items") == 0 and b["items"] >= 5:
            self.collapse_streak += 1
        else:
            self.collapse_streak = 0
        if self.collapse_streak >= 2:
            fired.append("R2_item_collapse")
        # R3 日期字段消失
        if (obs.get("ok") and (obs.get("items") or 0) > 0
                and obs.get("date_ratio") is not None and obs["date_ratio"] < 0.20
                and b["date_ratio"] >= 0.90):
            self.date_streak += 1
        else:
            self.date_streak = 0
        if self.date_streak >= 2:
            fired.append("R3_date_lost")
        # R4 正文长度突变
        if obs.get("ok") and b["bytes"] > 0:
            ratio = obs["bytes"] / b["bytes"]
            if abs(ratio - 1.0) > 0.50:
                self.len_streak += 1
            else:
                self.len_streak = 0
            if self.len_streak >= 2:
                fired.append("R4_body_shift")
        if fired:
            self.flags.append({"tick": tick, "rules": sorted(set(fired))})
        return sorted(set(fired))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=OUT_DEFAULT)
    ap.add_argument("--records", default=REC_DEFAULT)
    ap.add_argument("--ticks", type=int, default=N_TICKS)
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    os.makedirs(a.records, exist_ok=True)

    import requests
    log = os.path.join(a.records, "drift_server_log.jsonl")
    if os.path.exists(log):
        os.remove(log)
    total = N_STABLE + N_DRIFT
    srv = LocalServerCluster(sources=total, host_count=4, latency_ms=5, jitter_ms=2,
                             log_path=log, refresh_s=6.0, items=40).start()
    session = requests.Session()
    session.trust_env = False
    session.headers.update({"User-Agent": "StageF-DriftLab/1.0 (local synthetic only)"})
    urls = srv.feed_urls(total)
    dets = {i: Detector() for i in range(total)}
    timeline = []
    try:
        for tick in range(a.ticks):
            if tick == INJECT_AT_TICK:
                for src, mode in DRIFT_PLAN.items():
                    cnt = 3 if mode.startswith("streak") else 0
                    srv.set_mode(src, mode, cnt)
            with ThreadPoolExecutor(max_workers=16) as ex:
                obs = list(ex.map(lambda u: observe(u, session), urls))
            row = {"tick": tick, "injected": tick >= INJECT_AT_TICK, "sources": {}}
            for i, o in enumerate(obs):
                fired = dets[i].push(tick, o)
                row["sources"][i] = {"status": o.get("status"), "bytes": o.get("bytes"),
                                     "items": o.get("items"), "date_ratio": o.get("date_ratio"),
                                     "is_feed": o.get("is_feed"), "flags": fired}
            timeline.append(row)
            n_flag = sum(1 for s in row["sources"].values() if s["flags"])
            print("tick %2d  flagged=%2d" % (tick, n_flag), flush=True)
    finally:
        srv.stop()

    # ---- 汇总：检测延迟 & 误报
    per_source = {}
    for src in range(total):
        first_flag = None
        rules_hit: set[str] = set()
        for row in timeline:
            f = row["sources"][src]["flags"]
            if f:
                rules_hit.update(f)
                if first_flag is None:
                    first_flag = row["tick"]
        per_source[src] = {
            "kind": "drift" if src in DRIFT_PLAN else "stable",
            "injected_mode": DRIFT_PLAN.get(src),
            "first_flag_tick": first_flag,
            "detection_latency_ticks": (None if first_flag is None else first_flag - INJECT_AT_TICK),
            "rules": sorted(rules_hit),
            "flag_count": sum(1 for row in timeline if row["sources"][src]["flags"]),
        }
    drift_rows = [v for k, v in per_source.items() if v["kind"] == "drift"]
    stable_rows = [v for k, v in per_source.items() if v["kind"] == "stable"]
    stable_fp_sources = [v for v in stable_rows if v["first_flag_tick"] is not None]
    lat = [v["detection_latency_ticks"] for v in drift_rows if v["detection_latency_ticks"] is not None]
    undetected = [v["injected_mode"] for v in drift_rows if v["detection_latency_ticks"] is None]

    payload = {
        "schema": "se_v06.stage_f.drift/1",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "realness": ("REALLY MEASURED：真实 HTTP 请求打本地 synthetic server（无外网）"),
        "config": {"n_stable": N_STABLE, "n_drift": N_DRIFT, "ticks": a.ticks,
                   "inject_at_tick": INJECT_AT_TICK, "baseline_ticks": BASELINE_TICKS,
                   "drift_plan": DRIFT_PLAN, "rules": RULES,
                   "politeness_note": ("本实验对 localhost 单机集群并发取回，不施加 per-host 间隔；"
                                       "礼貌性由 run_local_http_benchmark.py 的 politeness 臂单独度量")},
        "detection": {
            "per_source": per_source,
            "detected_count": len(lat),
            "drift_count": len(drift_rows),
            "mean_latency_ticks": round(statistics.mean(lat), 2) if lat else None,
            "max_latency_ticks": max(lat) if lat else None,
            "undetected_modes": undetected,
        },
        "false_positives": {
            "stable_sources": len(stable_rows),
            "stable_sources_flagged": len(stable_fp_sources),
            "fp_rate_per_source": round(len(stable_fp_sources) / len(stable_rows), 4) if stable_rows else 0.0,
            "fp_flagged_details": stable_fp_sources,
            "read_note": ("误报按『稳定源在整个 24 tick 内是否被任何规则命中』计；"
                          "若 R4 因 reflow/token 抖动触发，会在 fp_flagged_details 里给出具体规则"),
        },
        "timeline": timeline,
        "server_log": os.path.relpath(log, HERE),
    }
    js = os.path.join(a.out, "stage_f_drift_results.json")
    with open(js, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    csv_path = os.path.join(a.out, "stage_f_drift_results.csv")
    with open(csv_path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["src", "kind", "injected_mode", "first_flag_tick",
                                           "detection_latency_ticks", "flag_count", "rules"],
                           extrasaction="ignore")
        w.writeheader()
        for src, v in per_source.items():
            row = dict(v)
            row["src"] = src
            row["rules"] = "|".join(v["rules"])
            w.writerow(row)
    print("\nwrote:\n  %s\n  %s" % (js, csv_path))
    print("detected %d/%d drift sources, mean latency %s ticks, undetected=%s"
          % (len(lat), len(drift_rows), payload["detection"]["mean_latency_ticks"], undetected))
    print("false positives: %d/%d stable sources"
          % (len(stable_fp_sources), len(stable_rows)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
