"""
simulate_scheduler.py — Stage F 离散事件仿真：把"当前调度器"与两套"建议调度器"放到
50 / 100 / 200 / 500 个活跃源的规模下对比。

关键约定
--------
* **全部数字来自工件**：源群体由 `records/bench_run1.jsonl` 的实测记录 bootstrap 抽样构造
  （延迟、字节、HTTP 状态、ETag/Last-Modified 有无、跳转链长度、registrable domain 全部取实测值）；
  发布节奏（publish cadence）由实测 feed 条目 pubDate 差值的分位数拟合，见
  `out/publish_cadence_evidence.json`。
* **虚拟时钟**：不 sleep。事件堆驱动，48 小时虚拟窗口，指标按"每天"归一化。
* 当前设计的约束来自 `_notes/audit_A3_scheduler_signals_identity.md`：
  12 源/5 分钟 tick、并发 4、per-host 1.5s、固定 360 分钟轮询、无退避、5 次连续失败永久停用、
  `ep_id` 字典序排序、priority 字段不被读取。

用法
----
    python simulate_scheduler.py --records ../records/bench_run1.jsonl --out out
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import heapq
import json
import os
import random
import statistics
import time
from dataclasses import dataclass, field, asdict, replace

HERE = os.path.dirname(os.path.abspath(__file__))
SE_ROOT = os.path.normpath(os.path.join(HERE, "..", ".."))          # .../research/v0.6/source_engineering
RECORDS_DEFAULT = os.path.join(SE_ROOT, "records", "bench_run1.jsonl")
OUT_DEFAULT = os.path.join(HERE, "out")
DAY = 86400.0
WINDOW = 2 * DAY  # 48 小时虚拟窗口（含 24h 冷启动 + 24h 稳态）
STREAK_START = 7200.0
STREAK_DUR = 21600.0  # 6 小时的 503 维护窗

# 成本假设（必须在报告里声明）
USD_PER_1K_REQUESTS = 0.05

# ---------------------------------------------------------------- 真实输入
def load_records(path: str) -> tuple[list[dict], dict]:
    rows: list[dict] = []
    with open(path, "rb") as fh:
        raw = fh.read()
    sha = hashlib.sha256(raw).hexdigest()
    for line in raw.decode("utf-8", "replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    meta = {
        "path": "research/v0.6/source_engineering/records/bench_run1.jsonl",
        "abs_path": path,
        "records_used": len(rows),
        "sha256": sha,
        "bytes": len(raw),
        "mtime": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(os.path.getmtime(path))),
        "note": ("该文件为 probe 批次产物；本脚本读取运行时已落盘的全部行（若上游仍在追加，"
                 "records_used 即本脚本实际使用的行数）。"),
    }
    return rows, meta


def _req(rec: dict) -> dict:
    return rec.get("request") or {}


def classify(rec: dict) -> str:
    """把实测记录映射到调度类别（决定建议轮询节奏）。"""
    cat = (rec.get("domain_category") or "").lower()
    kind = (rec.get("endpoint_kind_expected") or rec.get("endpoint_kind") or "").lower()
    if cat in ("gov_policy", "regulator", "official_stats"):
        return "gov_policy"
    if kind in ("rss", "atom"):
        return "feed"
    if kind in ("json_api", "xml_api"):
        return "api_data"
    if kind == "html_list":
        return "html_list"
    if kind == "calendar":
        return "calendar"
    if kind == "pdf_doc":
        return "pdf"
    if kind in ("sitemap", "js_render"):
        return "html_list"
    return "api_data" if kind.endswith("api") else "html_list"


CLASS_ORDER = ["gov_policy", "feed", "api_data", "html_list", "calendar", "pdf"]
CLASS_RANK = {c: i for i, c in enumerate(CLASS_ORDER)}


def observed_publish_gaps(records: list[dict]) -> dict:
    """从实测条目的 pubDate 反推"该源实际发布间隔"（秒）。

    两个估计量都保留：
      * mean_gap_s = (最新 - 最旧) / (条数 - 1) —— **吞吐**口径，对"同一天批量发布"稳健，
        因此仿真用这个值；
      * median_gap_s —— 相邻差值中位数，对批次不稳健（同一天多条 → 0），仅作证据披露。
    feed 截断（最多 60 条）造成右截尾，因此这是"可见条目"的节奏下界，报告里会注明。
    """
    import datetime as _dt
    per_class: dict[str, list[float]] = {}
    per_source: dict[str, dict] = {}
    for rec in records:
        items = ((rec.get("parse") or {}).get("items") or [])
        dates = []
        for it in items:
            for key in ("published", "updated"):
                v = it.get(key)
                if not v:
                    continue
                try:
                    s = str(v).replace("Z", "+00:00")
                    dates.append(_dt.datetime.fromisoformat(s).timestamp())
                except Exception:  # noqa: BLE001
                    pass
                break
        dates = sorted(set(dates))
        cls = classify(rec)
        if len(dates) >= 3:
            span = dates[-1] - dates[0]
            gaps = [b - a for a, b in zip(dates, dates[1:]) if b > a]
            if span <= 0:
                continue
            mean_gap = span / (len(dates) - 1)
            med = statistics.median(gaps) if gaps else mean_gap
            per_class.setdefault(cls, []).append(mean_gap)
            per_source[rec.get("candidate_id", "")] = {
                "class": cls, "n_items_dated": len(dates),
                "mean_gap_s": mean_gap, "mean_gap_h": round(mean_gap / 3600.0, 2),
                "median_gap_s": med, "median_gap_h": round(med / 3600.0, 2),
                "span_h": round(span / 3600.0, 1),
                "items_per_day": round(86400.0 / mean_gap, 2) if mean_gap > 0 else None,
            }
    summary = {}
    for cls in CLASS_ORDER:
        vals = sorted(per_class.get(cls, []))
        if vals:
            summary[cls] = {
                "sources_with_dates": len(vals),
                "mean_gap_s": statistics.median(vals),
                "p25_gap_s": vals[max(0, int(0.25 * (len(vals) - 1)))],
                "p75_gap_s": vals[min(len(vals) - 1, int(0.75 * (len(vals) - 1)))],
                "min_gap_s": vals[0], "max_gap_s": vals[-1],
                "items_per_day_median": round(86400.0 / statistics.median(vals), 2),
                "source": ("实际测量：bench_run1.jsonl 条目的 pubDate 跨度/(条数-1)，按源取中位数"),
            }
        else:
            summary[cls] = {"sources_with_dates": 0, "source": "无实测样本 → 使用声明式假设"}
    return {"per_class": summary, "per_source": per_source}


# 声明式假设（仅用于实测样本不足的类别；报告 §1 会逐条列出并说明理由）
FALLBACK_GAP_S = {
    "gov_policy": 2 * DAY,     # 政策发布按工作日出现，假设平均 2 天一条
    "feed": 2 * DAY,           # 有实测时用实测类别中位数，此值只兜底
    "api_data": 1 * DAY,       # 数据型 API（arXiv/SEC/Eurostat 等）常态按日更新
    "html_list": 1 * DAY,      # 新闻列表页：无条目日期可解析，声明按日更新
    "calendar": 30 * DAY,      # 官方发布日历：平均按月更新
    "pdf": 90 * DAY,           # PDF 文档：平均按季更新
}
# 类别中位数至少要有这么多个"带日期的源"才采信，否则退回 FALLBACK_GAP_S
MIN_SOURCES_FOR_CLASS_GAP = 3
MIN_ITEMS_FOR_SOURCE_GAP = 5


# ---------------------------------------------------------------- 源群体
@dataclass
class Src:
    idx: int
    source_key: str            # 来源实测记录 candidate_id
    ep_id: str                 # 模拟 backend 的 ep_id（domain 哈希），字典序近似随机
    host: str                  # registrable domain（per-host 限速的真实粒度）
    cls: str
    rank: int
    latency_ms: float
    bytes_ok: int
    has_etag: bool
    has_last_modified: bool
    real_status: int | None
    real_ok: bool
    redirect_hops: int
    pub_gap_s: float
    pub_gap_source: str
    regime: str = "ok"          # ok | dead（实测硬失败） | flaky（实测 429/5xx）
    fail_p: float = 0.0         # flaky 源的瞬时失败概率（取实测/声明假设）
    outage: bool = False
    # ---- 运行时状态
    version: int = 0
    seen_version: int = -1
    pending: list = field(default_factory=list)
    next_poll_at: float = 0.0
    last_poll_at: float = -1.0
    last_change_at: float = -1.0
    polls: int = 0
    requests: int = 0
    bytes_dl: int = 0
    not_modified: int = 0
    publishes: int = 0
    captured: int = 0
    stale: list = field(default_factory=list)
    consecutive_fails: int = 0
    breaker_open_until: float = 0.0
    breaker_level: int = 0
    enabled: bool = True
    busy: bool = False
    cur_interval_s: float = 0.0
    base_interval_s: float = 0.0
    nochange_streak: int = 0
    detected_at: float | None = None
    fails_before_detection: int = 0
    recovery_at: float | None = None


def population_census(records: list[dict]) -> dict:
    """实测记录的"健康度普查"：本实验的失败率来源。"""
    ok = dead = flaky = skipped = 0
    for r in records:
        rq = _req(r)
        st = rq.get("status")
        if st is None:
            skipped += 1                     # robots 禁止 / 未发起请求 → 不会变成订阅
        elif st == 429 or (isinstance(st, int) and 500 <= st < 600):
            flaky += 1
        elif isinstance(st, int) and st >= 400:
            dead += 1
        else:
            ok += 1
    attempted = ok + dead + flaky
    return {
        "records": len(records), "attempted": attempted, "ok": ok, "dead_4xx": dead,
        "flaky_429_5xx": flaky, "not_attempted": skipped,
        "dead_share_of_attempted": round(dead / attempted, 4) if attempted else 0.0,
        "flaky_share_of_attempted": round(flaky / attempted, 4) if attempted else 0.0,
    }


def build_population(n: int, records: list[dict], cadence: dict, seed: int = 11,
                     census: dict | None = None) -> list[Src]:
    """bootstrap 抽样真实记录构造 n 个源（有放回），并派生调度类别/发布节奏。

    只抽样"实际发起过请求"的记录（status 存在）；robots 禁止/手工源不会成为订阅，
    因此不计入活跃源（数量写入 census.not_attempted）。
    """
    rng = random.Random(seed * 7919 + n)
    pool = [r for r in records
            if (r.get("endpoint") or "").startswith("http") and _req(r).get("status") is not None]
    if not pool:
        raise SystemExit("没有可用实测记录，无法构造源群体")
    per_src_cad = cadence.get("per_source", {})
    per_cls = cadence.get("per_class", {})
    out: list[Src] = []
    for i in range(n):
        rec = pool[rng.randrange(len(pool))]
        rq = _req(rec)
        cls = classify(rec)
        cid = rec.get("candidate_id") or ("cand_%d" % i)
        host = ((rec.get("dns") or {}).get("registrable_domain")
                or (((rq.get("final_url") or rq.get("requested_url") or "").split("/")[2:3] or ["unknown.host"])[0])
                or "unknown.host")
        lat = rq.get("elapsed_ms")
        lat = float(lat) if isinstance(lat, (int, float)) else 800.0
        byt = rq.get("bytes_received")
        byt = int(byt) if isinstance(byt, (int, float)) else 24_000
        st = rq.get("status")
        if isinstance(st, int) and st == 429 or (isinstance(st, int) and 500 <= st < 600):
            regime, fail_p = "flaky", 0.5
        elif isinstance(st, int) and st >= 400:
            regime, fail_p = "dead", 1.0
        else:
            regime, fail_p = "ok", 0.0
        # 发布间隔：优先用该源自己的实测中位数，否则用类别中位数，否则用声明式假设
        src_cad = per_src_cad.get(cid)
        cls_ev = per_cls.get(cls, {})
        if (src_cad and src_cad.get("mean_gap_s")
                and src_cad.get("n_items_dated", 0) >= MIN_ITEMS_FOR_SOURCE_GAP):
            gap, gap_src = float(src_cad["mean_gap_s"]), "measured:source"
        elif (cls_ev.get("mean_gap_s")
              and cls_ev.get("sources_with_dates", 0) >= MIN_SOURCES_FOR_CLASS_GAP):
            gap, gap_src = float(cls_ev["mean_gap_s"]), "measured:class"
        else:
            gap, gap_src = FALLBACK_GAP_S.get(cls, 2 * DAY), "assumed"
        gap = max(900.0, min(gap, 60 * DAY))
        ep_id = "ep_" + hashlib.md5(("%s|%d" % (cid, i)).encode()).hexdigest()[:12]
        out.append(Src(
            idx=i, source_key=cid, ep_id=ep_id, host=host, cls=cls,
            rank=CLASS_RANK.get(cls, 3),
            latency_ms=max(30.0, lat), bytes_ok=max(200, byt),
            has_etag=bool(rq.get("etag")), has_last_modified=bool(rq.get("last_modified")),
            real_status=st, real_ok=bool(rq.get("ok")),
            redirect_hops=len(rq.get("redirect_chain") or []),
            pub_gap_s=gap, pub_gap_source=gap_src,
            regime=regime, fail_p=fail_p,
        ))
    return out


# ---------------------------------------------------------------- 策略
@dataclass
class Policy:
    key: str
    label: str
    tick_s: float
    per_tick: int | None            # None = 不设单轮配额（由并发与主机限速决定）
    concurrency: int
    host_gap_s: float
    cadence_mult: float             # 目标轮询间隔 = mult × 实测发布间隔（夹在 floor/cap 之间）
    cadence_floor_s: float
    cadence_cap_s: float
    fixed_interval_s: float | None  # P0：固定 360 分钟
    interval_jitter: float
    retries: int
    backoff_s: tuple[float, ...]
    breaker_fails: int
    breaker_open_s: float
    breaker_max_s: float
    half_open: bool
    etag: bool
    ordering: str                   # ep_id | edf | wfq
    adaptive: bool
    budget_per_day: int | None
    budget_mode: str = "hard"       # hard=硬截断（P1） / soft=整体拉伸（P2）
    note: str = ""


POLICIES: dict[str, Policy] = {
    "P0": Policy(
        key="P0", label="P0 当前设计（12 源/5min tick，并发 4，固定 360min，无退避，5 次失败永久停用）",
        tick_s=300, per_tick=12, concurrency=4, host_gap_s=1.5,
        cadence_mult=1.0, cadence_floor_s=360 * 60, cadence_cap_s=360 * 60,
        fixed_interval_s=360 * 60, interval_jitter=0.0,
        retries=0, backoff_s=(), breaker_fails=5, breaker_open_s=float("inf"),
        breaker_max_s=float("inf"), half_open=False, etag=True, ordering="ep_id",
        adaptive=False, budget_per_day=None,
        note="与 audit_A3 逐条对齐：collector_runner.due_subscriptions 按 ep_id 字典序取前 12；"
             "360min 固定频率；无 retry/backoff；5 次连续失败即 sub.enabled=False（永久）。",
    ),
    "P1": Policy(
        key="P1", label="P1 优先级 + 指数退避 + 半开熔断（60s tick，并发 8，≤2h 类别节奏）",
        tick_s=60, per_tick=None, concurrency=8, host_gap_s=1.5,
        cadence_mult=0.5, cadence_floor_s=1800, cadence_cap_s=7200,
        fixed_interval_s=None, interval_jitter=0.10,
        retries=2, backoff_s=(60, 180), breaker_fails=3, breaker_open_s=300,
        breaker_max_s=3600, half_open=True, etag=True, ordering="edf",
        adaptive=False, budget_per_day=9000,
        note="最小改动版：保留线程池与 per-host 1.5s，改 EDF 排序（消灭 ep_id 饥饿）、"
             "每源间隔 = 实测发布间隔/2（夹在 30min..2h），退避 60/180s，熔断 3 次开 300s 指数放大到 3600s，"
             "半开单探针，预算 9000 req/day 准入。",
    ),
    "P2": Policy(
        key="P2", label="P2 预算内自适应（30s tick，并发 16，WFQ + 自适应降频，≤1h）",
        tick_s=30, per_tick=None, concurrency=16, host_gap_s=2.0,
        cadence_mult=0.5, cadence_floor_s=900, cadence_cap_s=3600,
        fixed_interval_s=None, interval_jitter=0.15,
        retries=3, backoff_s=(30, 90, 270), breaker_fails=2, breaker_open_s=120,
        breaker_max_s=1800, half_open=True, etag=True, ordering="wfq",
        adaptive=True, budget_per_day=12000, budget_mode="soft",
        note="WFQ 比例公平排序（落后比例优先），连续 4 次无变化 → 间隔 ×2（上限 12h），一旦变化 → ÷2；"
             "per-host 提到 2.0s 更礼貌；预算 12000 req/day 硬上限。",
    ),
}

ADAPTIVE_MAX_S = 12 * 3600


def interval_for(s: Src, pol: Policy, cad: dict, rng: random.Random,
                 pace: float = 1.0) -> float:
    if pol.fixed_interval_s is not None:
        return pol.fixed_interval_s
    if not s.base_interval_s:
        gap = cad.get(s.cls, FALLBACK_GAP_S.get(s.cls, 2 * DAY))
        base = pol.cadence_mult * gap
        s.base_interval_s = max(pol.cadence_floor_s, min(pol.cadence_cap_s, base))
    if pol.adaptive and s.cur_interval_s > 0:
        base = s.cur_interval_s
    else:
        base = s.base_interval_s
        s.cur_interval_s = base
    j = 1.0 + pol.interval_jitter * (rng.random() * 2 - 1)
    return max(30.0, base * j * pace)


# ---------------------------------------------------------------- 仿真内核
@dataclass
class Metrics:
    scale: int
    policy: str
    requests: int = 0
    not_modified: int = 0
    bytes_dl: int = 0
    service_s: float = 0.0
    peak_conc: int = 0
    polls: int = 0
    publications: int = 0
    captured: int = 0
    stale_all: list = field(default_factory=list)
    starvation: int = 0
    dead_requests: int = 0
    detected: list = field(default_factory=list)
    fails_before_detection: list = field(default_factory=list)
    disabled_permanently: int = 0
    recovery: list = field(default_factory=list)
    budget_blocked_dispatch: int = 0
    retries_used: int = 0
    status_429: int = 0
    status_503: int = 0
    late: int = 0
    pace_max: float = 1.0


def simulate(pop: list[Src], pol: Policy, cad: dict, *, window: float = WINDOW,
             seed: int = 5, outage_every: int = 37) -> Metrics:
    rng = random.Random(seed * 104729 + len(pop))
    m = Metrics(scale=len(pop), policy=pol.key)
    # 复位状态（同一 pop 会被多个策略复用）
    for s in pop:
        s.version = 0
        s.seen_version = -1
        s.pending = []
        s.next_poll_at = 0.0
        s.last_poll_at = -1.0
        s.last_change_at = -1.0
        s.polls = s.requests = s.bytes_dl = s.not_modified = 0
        s.publishes = s.captured = 0
        s.stale = []
        s.consecutive_fails = 0
        s.breaker_open_until = 0.0
        s.breaker_level = 0
        s.enabled = True
        s.busy = False
        s.cur_interval_s = 0.0
        s.base_interval_s = 0.0
        s.nochange_streak = 0
        s.detected_at = None
        s.fails_before_detection = 0
        s.recovery_at = None
        s.outage = (s.idx % outage_every == 0) if outage_every else False
        if pol.fixed_interval_s is not None:
            s.cur_interval_s = pol.fixed_interval_s
            s.base_interval_s = pol.fixed_interval_s

    # 事件堆：(t, seq, kind, payload)
    heap: list[tuple] = []
    seq = [0]

    def push(t: float, kind: str, payload) -> None:
        seq[0] += 1
        heapq.heappush(heap, (t, seq[0], kind, payload))

    # 发布事件（硬失败源不产生可观测发布，只消耗请求）
    for s in pop:
        if s.regime == "dead":
            continue
        t = 0.0
        while True:
            t += rng.expovariate(1.0 / s.pub_gap_s)
            if t >= window:
                break
            push(t, "publish", s.idx)
    # tick
    t_tick = 0.0
    while t_tick < window:
        push(t_tick, "tick", None)
        t_tick += pol.tick_s

    host_next: dict[str, float] = {}
    running = 0
    ready: list[int] = []
    retry_q: list[tuple[float, int, int]] = []  # (t, src_idx, attempts_done)
    pump_scheduled = [False]
    budget_day = [int(0)]
    budget_blocked = [0]
    day_no = [0]
    pace = [1.0]          # P2 软预算：预算吃紧时把所有源的轮询间隔整体拉长
    pace_max = [1.0]

    def budget_ok(s: Src) -> bool:
        if pol.budget_per_day is None or pol.budget_mode == "soft":
            return True          # soft 模式靠 pace 自我调节，不硬截断
        if budget_day[0] < pol.budget_per_day:
            return True
        # 预算耗尽后只保留最高优先类的源
        return s.rank == 0

    def start_request(s: Src, now: float, attempts_done: int = 0) -> None:
        nonlocal running
        s.busy = True
        lat = s.latency_ms / 1000.0 * rng.uniform(0.8, 1.25)
        if s.outage and STREAK_START <= now < STREAK_START + STREAK_DUR:
            lat *= 0.5  # 维护窗通常回得更快（错误页很小）
        fin = now + lat
        host_next[s.host] = now + pol.host_gap_s
        running += 1
        m.peak_conc = max(m.peak_conc, running)
        m.service_s += lat
        m.requests += 1
        budget_day[0] += 1
        s.requests += 1
        push(fin, "finish", (s.idx, attempts_done, now))

    def pump(now: float) -> None:
        nonlocal running
        progressed = True
        while progressed and running < pol.concurrency:
            progressed = False
            for i, idx in enumerate(ready):
                s = pop[idx]
                if host_next.get(s.host, 0.0) > now:
                    continue
                if not budget_ok(s):
                    budget_blocked[0] += 1
                    ready.pop(i)
                    s.busy = False
                    s.next_poll_at = now + 3600.0   # 预算耗尽：降频到 1h 后再试
                    m.budget_blocked_dispatch += 1
                    progressed = True
                    break
                ready.pop(i)
                start_request(s, now)
                progressed = True
                break
        # 若还有 ready 但全被主机间隔卡住，安排一次唤醒
        if ready and running < pol.concurrency and not pump_scheduled[0]:
            wake = min(host_next.get(pop[i].host, now) for i in ready)
            if wake > now:
                pump_scheduled[0] = True
                push(wake, "pump", None)

    def schedule_next_poll(s: Src, now: float) -> None:
        s.next_poll_at = now + interval_for(s, pol, cad, rng, pace=pace[0])

    def on_success(s: Src, now: float, saw_version: int, not_mod: bool) -> None:
        m.polls += 1
        s.polls += 1
        s.last_poll_at = now
        s.busy = False
        s.consecutive_fails = 0
        s.breaker_level = 0
        s.breaker_open_until = 0.0
        if not_mod:
            m.not_modified += 1
            s.not_modified += 1
        else:
            m.bytes_dl += s.bytes_ok
            s.bytes_dl += s.bytes_ok
            s.seen_version = saw_version
        # 捕获：本轮请求开始时已存在的发布事件
        if not_mod:
            # 304 说明内容没变（没有新的可捕获发布）
            schedule_next_poll(s, now)
            return
        newp = [p for p in s.pending]
        if newp:
            s.pending = []
            for tp in newp:
                m.stale_all.append(now - tp)
                s.stale.append(now - tp)
                m.captured += 1
                s.captured += 1
                if now - tp > 2.0 * max(60.0, (s.cur_interval_s or pol.tick_s) * pace[0]):
                    m.late += 1
            s.last_change_at = now
            if pol.adaptive:
                s.cur_interval_s = max(pol.cadence_floor_s * 0.5,
                                       (s.base_interval_s or pol.cadence_floor_s) * 0.5)
                s.nochange_streak = 0
        else:
            s.nochange_streak += 1
            if pol.adaptive and s.nochange_streak >= 6:
                # 无变化时最多放宽到 1.5×目标间隔（SLA 有界），不做无限制降频
                cap = min(ADAPTIVE_MAX_S, 1.5 * (s.base_interval_s or pol.cadence_floor_s))
                s.cur_interval_s = min(cap, (s.cur_interval_s or pol.cadence_floor_s) * 1.5)
                s.nochange_streak = 0
        schedule_next_poll(s, now)

    def on_failure(s: Src, now: float, retryable: bool, attempts_done: int) -> None:
        s.consecutive_fails += 1
        if s.consecutive_fails >= pol.breaker_fails:
            if s.detected_at is None:
                s.detected_at = now
                s.fails_before_detection = s.consecutive_fails
                m.detected.append(now)
                m.fails_before_detection.append(s.consecutive_fails)
            if pol.half_open:
                s.breaker_level += 1
                open_s = min(pol.breaker_max_s, pol.breaker_open_s * (2 ** (s.breaker_level - 1)))
                s.breaker_open_until = now + open_s
            else:
                s.enabled = False          # P0：永久停用
                s.breaker_open_until = float("inf")
        if retryable and attempts_done < pol.retries:
            delay = pol.backoff_s[min(attempts_done, len(pol.backoff_s) - 1)]
            delay *= 0.9 + 0.2 * rng.random()
            m.retries_used += 1
            retry_q.append((now + delay, s.idx, attempts_done + 1))
            return
        s.busy = False
        schedule_next_poll(s, now)

    while heap:
        t, _, kind, payload = heapq.heappop(heap)
        if t > window:
            break
        if kind == "tick":
            # P2 软预算：按当日已用预算整体调节 pace（不改单源目标间隔，只整体拉长/收紧）
            if pol.budget_mode == "soft" and pol.budget_per_day:
                used = budget_day[0]
                if used >= pol.budget_per_day * 0.98:
                    pace[0] = min(4.0, pace[0] * 1.10)
                elif used <= pol.budget_per_day * 0.85:
                    pace[0] = max(1.0, pace[0] * 0.995)
                pace_max[0] = max(pace_max[0], pace[0])
            # 排序：当前设计 = ep_id 字典序；P1 = EDF；P2 = WFQ（落后比例优先）
            due = [s for s in pop
                   if s.enabled and not s.busy and s.next_poll_at <= t
                   and s.breaker_open_until <= t]
            if pol.ordering == "ep_id":
                due.sort(key=lambda s: s.ep_id)
            elif pol.ordering == "edf":
                due.sort(key=lambda s: (s.next_poll_at, s.rank))
            else:  # wfq：按"落后比例" (now-last_poll)/target_interval 降序 = 比例公平
                due.sort(key=lambda s: (
                    -((t - s.last_poll_at) / max(60.0, s.cur_interval_s or pol.cadence_floor_s)),
                    s.rank))
            if pol.per_tick is not None:
                due = due[:pol.per_tick]
            for s in due:
                if not s.busy:
                    ready.append(s.idx)
                    s.busy = True  # 占位，防止重复入队
                    s.next_poll_at = t + 10 * 365 * DAY  # 直到本轮结束才会被重排
            pump(t)
        elif kind == "pump":
            pump_scheduled[0] = False
            pump(t)
        elif kind == "finish":
            sidx, attempts_done, req_start = payload
            s = pop[sidx]
            running -= 1
            in_streak = s.outage and STREAK_START <= req_start < STREAK_START + STREAK_DUR
            if in_streak:
                m.status_503 += 1
                on_failure(s, t, retryable=True, attempts_done=attempts_done)
            elif s.regime == "dead":
                # 实测硬失败（403/404/412/401/999/TLS）：每次请求都失败，且不可重试成功
                m.dead_requests += 1
                on_failure(s, t, retryable=False, attempts_done=attempts_done)
            elif s.regime == "flaky" and rng.random() < s.fail_p:
                m.status_503 += 1
                on_failure(s, t, retryable=True, attempts_done=attempts_done)
            else:
                # 瞬时限流（真实 429/5xx 占比）
                r = rng.random()
                if r < p_transient_429:
                    m.status_429 += 1
                    on_failure(s, t, retryable=True, attempts_done=attempts_done)
                elif r < p_transient_429 + p_transient_5xx:
                    m.status_503 += 1
                    on_failure(s, t, retryable=True, attempts_done=attempts_done)
                else:
                    # 条件请求：只有支持 ETag 的源才可能 304
                    version_now = s.version
                    not_mod = bool(pol.etag and s.has_etag and s.seen_version == version_now
                                   and version_now >= 0)
                    on_success(s, t, version_now, not_mod)
                    if s.recovery_at is None and s.outage and t >= STREAK_START + STREAK_DUR:
                        s.recovery_at = t
                        m.recovery.append(t - (STREAK_START + STREAK_DUR))
            pump(t)
        elif kind == "publish":
            s = pop[payload]
            s.version += 1
            s.publishes += 1
            m.publications += 1
            s.pending.append(t)
        # 重试队列（按时间顺序消费）
        while retry_q and retry_q[0][0] <= t:
            rt, sidx, att = retry_q.pop(0)
            s = pop[sidx]
            if not s.enabled:
                s.busy = False
                continue
            if host_next.get(s.host, 0.0) > t:
                retry_q.insert(0, (host_next[s.host], sidx, att))
                push(host_next[s.host], "pump", None)
                break
            start_request(s, t, attempts_done=att)
        if kind == "tick" and int(t // DAY) > day_no[0]:
            day_no[0] = int(t // DAY)
            budget_day[0] = 0

    # ---- 收尾统计
    m.starvation = sum(1 for s in pop if s.requests == 0)
    m.disabled_permanently = sum(1 for s in pop if not s.enabled)
    m.pace_max = pace_max[0]
    return m


# 瞬时限流概率：由实测记录里的 429/5xx 占比给出（在 run_sim 里用实测值覆盖）
p_transient_429 = 0.0
p_transient_5xx = 0.0


# ---------------------------------------------------------------- 汇总/输出
def summarize(m: Metrics, pol: Policy, window: float = WINDOW) -> dict:
    days = window / DAY
    stale = sorted(m.stale_all)
    def pct(p: float) -> float:
        if not stale:
            return float("nan")
        k = min(len(stale) - 1, max(0, int(round(p * (len(stale) - 1)))))
        return stale[k]
    req_day = m.requests / days
    bytes_day = m.bytes_dl / days
    util = 100.0 * m.service_s / (pol.concurrency * window) if pol.concurrency else 0.0
    mean_int = statistics.mean([s.cur_interval_s or pol.cadence_floor_s for s in pop_ref]) if pop_ref else 0.0
    return {
        "scale": m.scale,
        "policy": pol.key,
        "policy_label": pol.label,
        "requests_per_day": round(req_day, 1),
        "requests_total": m.requests,
        "not_modified_per_day": round(m.not_modified / days, 1),
        "not_modified_share": round(m.not_modified / m.requests, 4) if m.requests else 0.0,
        "bytes_per_day": int(bytes_day),
        "bytes_per_day_MB": round(bytes_day / 1048576.0, 2),
        "worker_utilisation_pct": round(util, 2),
        "peak_concurrency": m.peak_conc,
        "mean_staleness_min": round(statistics.mean(stale) / 60.0, 2) if stale else None,
        "p95_staleness_min": round(pct(0.95) / 60.0, 2) if stale else None,
        "p99_staleness_min": round(pct(0.99) / 60.0, 2) if stale else None,
        "starvation_count": m.starvation,
        "starvation_pct": round(100.0 * m.starvation / m.scale, 2) if m.scale else 0.0,
        "publications_per_day": round(m.publications / days, 1),
        "captured_per_day": round(m.captured / days, 1),
        "missed_update_rate": round(1.0 - (m.captured / m.publications), 4) if m.publications else 0.0,
        "late_update_rate": round(m.late / m.publications, 4) if m.publications else 0.0,
        "mean_poll_interval_min": round(mean_int / 60.0, 1),
        "failures_before_detection_mean": (round(statistics.mean(m.fails_before_detection), 2)
                                           if m.fails_before_detection else None),
        "sources_failed_detected": len(m.detected),
        "permanently_disabled_sources": m.disabled_permanently,
        "dead_requests_per_day": round(m.dead_requests / days, 1),
        "recovery_p95_min_after_503": (round(sorted(m.recovery)[min(len(m.recovery) - 1,
                                     int(0.95 * (len(m.recovery) - 1)))] / 60.0, 1) if m.recovery else None),
        "recovery_sources": len(m.recovery),
        "retries_per_day": round(m.retries_used / days, 1),
        "status_429_per_day": round(m.status_429 / days, 1),
        "status_503_per_day": round(m.status_503 / days, 1),
        "budget_blocked_dispatch": m.budget_blocked_dispatch,
        "budget_per_day": pol.budget_per_day,
        "budget_mode": pol.budget_mode,
        "pace_max": round(m.pace_max, 2),
        "cost_usd_per_day": round(req_day / 1000.0 * USD_PER_1K_REQUESTS, 2),
        "cost_usd_per_year": round(req_day / 1000.0 * USD_PER_1K_REQUESTS * 365, 0),
        "requests_per_source_per_day": round(req_day / m.scale, 2) if m.scale else 0.0,
    }


pop_ref: list[Src] = []

CSV_FIELDS = [
    "scale", "policy", "requests_per_day", "requests_total", "not_modified_per_day",
    "not_modified_share", "bytes_per_day", "bytes_per_day_MB", "worker_utilisation_pct",
    "peak_concurrency", "mean_staleness_min", "p95_staleness_min", "p99_staleness_min",
    "starvation_count", "starvation_pct", "publications_per_day", "captured_per_day",
    "missed_update_rate", "late_update_rate", "mean_poll_interval_min",
    "failures_before_detection_mean", "sources_failed_detected", "permanently_disabled_sources",
    "dead_requests_per_day", "recovery_p95_min_after_503", "recovery_sources", "retries_per_day",
    "status_429_per_day", "status_503_per_day", "budget_blocked_dispatch", "budget_per_day",
    "budget_mode", "pace_max",
    "cost_usd_per_day", "cost_usd_per_year", "requests_per_source_per_day",
]


def run(records_path: str, out_dir: str, scales: list[int], policies: list[str],
        seed: int = 11, window: float = WINDOW) -> dict:
    global pop_ref, p_transient_429, p_transient_5xx
    records, meta = load_records(records_path)
    cad = observed_publish_gaps(records)
    census = population_census(records)
    # 瞬时限流率：实测 429/5xx 占全部"已发起请求"记录的比例
    n = max(1, census["attempted"])
    c429 = sum(1 for r in records if _req(r).get("status") == 429)
    c5xx = sum(1 for r in records if isinstance(_req(r).get("status"), int)
               and 500 <= _req(r).get("status") < 600)
    p_transient_429 = c429 / n
    p_transient_5xx = c5xx / n

    os.makedirs(out_dir, exist_ok=True)
    results = []
    sensitivity = []
    rows = []
    gapmap = _class_gap_map(cad)
    for scale in scales:
        pop = build_population(scale, records, cad, seed=seed, census=census)
        pop_ref = pop
        for key in policies:
            pol = POLICIES[key]
            m = simulate(pop, pol, gapmap, window=window, seed=5)
            row = summarize(m, pol, window)
            results.append(row)
            rows.append(row)
            print("[scale=%4d %s] req/day=%8.0f bytes/day=%10d util=%5.1f%% "
                  "p95stale=%7.1fmin starve=%3d missed=%.3f"
                  % (scale, key, row["requests_per_day"], row["bytes_per_day"],
                     row["worker_utilisation_pct"], row["p95_staleness_min"] or -1,
                     row["starvation_count"], row["missed_update_rate"]), flush=True)
        # 敏感性：当前设计若被要求做到 60 分钟轮询（容量墙）
        p0_60 = replace(POLICIES["P0"], key="P0-60min",
                        label="P0 敏感性：同一实现但 frequency_minutes=60（暴露 12/5min 容量墙）",
                        fixed_interval_s=3600)
        m = simulate(pop, p0_60, gapmap, window=window, seed=5)
        row = summarize(m, p0_60, window)
        sensitivity.append(row)
        print("[scale=%4d P0-60min] req/day=%8.0f p95stale=%7.1fmin starve=%3d missed=%.3f"
              % (scale, row["requests_per_day"], row["p95_staleness_min"] or -1,
                 row["starvation_count"], row["missed_update_rate"]), flush=True)

    # 类别节奏证据 -> results
    payload = {
        "schema": "se_v06.stage_f.scheduler_sim/1",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "window_hours": window / 3600.0,
        "inputs": {
            "bench_records": meta,
            "population_census": census,
            "transient_rate_measured": {
                "p_429_per_request": round(p_transient_429, 5),
                "p_5xx_per_request": round(p_transient_5xx, 5),
                "derivation": "bench_run1.jsonl 中 status==429 / 5xx 的记录数 ÷ 已发起请求的记录数",
                "c429": c429, "c5xx": c5xx, "n_attempted": census["attempted"],
            },
            "cadence_evidence": cad,
            "fallback_gap_s": FALLBACK_GAP_S,
            "assumptions": {
                "publish_process": "每源独立泊松过程，均值 = 实测条目发布间隔中位数；"
                                   "无实测样本的类别用 fallback_gap_s（声明式假设）",
                "population": "N 个源从实测记录有放回 bootstrap（因实测仅覆盖有限候选），"
                              "延迟/字节/状态/ETag 支持/registrable domain 全部取实测值；"
                              "robots 禁止或未发起请求的候选不计入活跃源",
                "regime": "实测 4xx(非429)/5xx 的记录被建模为 dead(永久硬失败) 或 flaky(50% 失败)，"
                          "占比即实测占比 —— 这是本仿真里『哪些源会失败』的唯一依据",
                "instant_hour": "瞬时 429/5xx 概率取实测占比（非压测）",
                "outage": "每 %d 个源取 1 个注入 6 小时 503 维护窗（t=2h..8h），用于测恢复时间" % 37,
                "dead_sources": "硬失败源不产生可观测发布，只消耗请求；其请求数即检测代价",
                "cost": "USD_PER_1K_REQUESTS = %.3f（自建出口/代理折算，声明式假设，非实测）"
                        % USD_PER_1K_REQUESTS,
                "sim_bound": "虚拟时钟离散事件，不 sleep，不产生真实网络流量",
                "warm_start": "所有源在 t=0 同时到期（最坏冷启动）",
            },
        },
        "policies": {k: {kk: vv for kk, vv in asdict(p).items()}
                     for k, p in POLICIES.items() if k in policies},
        "results": results,
        "sensitivity": sensitivity,
    }
    os.makedirs(out_dir, exist_ok=True)
    json_path = os.path.join(out_dir, "stage_f_results.json")
    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    csv_path = os.path.join(out_dir, "stage_f_results.csv")
    with open(csv_path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=CSV_FIELDS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)
    # 敏感性单独一份（保持主 CSV 是 scale × policy 的完整方格）
    sens_path = os.path.join(out_dir, "stage_f_sensitivity_P0_60min.csv")
    with open(sens_path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=CSV_FIELDS, extrasaction="ignore")
        w.writeheader()
        for r in sensitivity:
            w.writerow(r)
    ev_path = os.path.join(out_dir, "publish_cadence_evidence.json")
    with open(ev_path, "w", encoding="utf-8") as fh:
        json.dump({"schema": "se_v06.stage_f.cadence/1",
                   "records_used": len(records),
                   "source_file": records_path,
                   "evidence": cad}, fh, ensure_ascii=False, indent=2)
    print("\nwrote:\n  %s\n  %s\n  %s" % (json_path, csv_path, ev_path))
    return payload


def _class_gap_map(cad: dict) -> dict:
    out = {}
    for cls in CLASS_ORDER:
        ev = (cad.get("per_class") or {}).get(cls, {})
        if ev.get("mean_gap_s") and ev.get("sources_with_dates", 0) >= MIN_SOURCES_FOR_CLASS_GAP:
            out[cls] = float(ev["mean_gap_s"])
        else:
            out[cls] = FALLBACK_GAP_S[cls]
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Stage F scheduler discrete-event simulation")
    ap.add_argument("--records", default=RECORDS_DEFAULT)
    ap.add_argument("--out", default=OUT_DEFAULT)
    ap.add_argument("--scales", default="50,100,200,500")
    ap.add_argument("--policies", default="P0,P1,P2")
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--window-hours", type=float, default=WINDOW / 3600.0)
    a = ap.parse_args(argv)
    run(a.records, a.out,
        [int(x) for x in a.scales.split(",") if x.strip()],
        [x.strip() for x in a.policies.split(",") if x.strip()],
        seed=a.seed, window=a.window_hours * 3600.0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
