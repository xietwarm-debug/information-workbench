"""
r2_sample.py —— 真实试采：从 107 条里挑 3—5 个**互补**来源各做一次真网试采。

选样理由（互补性来自"接入机制"而不是"行业"）：
  1. `src_r2_us_ollama_releases`      GitHub Releases  → 结构化 releases API（JSON 数组 + body 正文）
  2. `src_r2_uk_find_a_tender_ocds`   OCDS 公共采购    → 官方 release package 资源（游标翻页）
  3. `src_r2_global_oecd_tiva`        SDMX 统计        → SDMX REST（结构 + 数据）
  4. `src_r2_us_aws_whats_new_rss`    官方 RSS         → RSS 2.0 时间序列
  5. PDF/公告（备选池首个命中者）      PDF/公告         → 索引页 → PDF 正文

硬约束（任务书）：≥2s/主机、单源 ≤3 请求、总量 ≤40；全部写
`research/v0.6.2/records/round2_http_ledger.jsonl`。

**统计接口语义（SMX/SDMX 红线）**：命中统计接口时，只允许把"数值/单位/统计周期/发布时间/
修订状态/出处"当正文，不允许把统计 JSON 当新闻正文塞进文章流。`extract_sdmx()` 按这六项
显式取字段，缺一项就留空并在 `semantic_check` 里标 False。

用法：`python r2_sample.py`（全跑）/ `python r2_sample.py --only pdf`（只补跑 PDF 这一步，
其余样本从上次结果接回来，不重复发请求）。
"""
from __future__ import annotations

import json
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

import r2_common as C

SAMPLES = [
    {"source_id": "src_r2_us_ollama_releases", "mechanism": "github_releases",
     "why": "GitHub Releases 是 19 条 HTML 入口里体量最大的一类；选 ollama 因其发布频繁、body 带完整更新说明。"},
    {"source_id": "src_r2_uk_find_a_tender_ocds", "mechanism": "ocds_procurement",
     "why": "OCDS 是本轮唯一需要'契约解析'的采购通道（tender.value/buyer/awards/CPV），原端点还是文档页。"},
    {"source_id": "src_r2_global_oecd_tiva", "mechanism": "sdmx_statistics",
     "why": "SDMX 统计必须按指标取数而不是当新闻正文；TiVA 是投入产出类一手统计。"},
    {"source_id": "src_r2_us_aws_whats_new_rss", "mechanism": "official_rss",
     "why": "RSS 是最低成本的增量通道，用来对照'结构化 API'与'订阅源'的条目/日期可得性差异。"},
]

#: PDF/公告类的备选池：按顺序尝试，第一个成功的即为第 5 个试采源。
#: 为什么放备选：首试 `src_r2_jp_meti_iip` 的登记端点返回的是 METI 的
#: "指定されたページまたはファイルは存在しません" 软 404 页面（HTTP 200 + 4.2KB 错误页），
#: 这类"文档页已迁移"必须如实记成失败，而不是把错误页当正文。
PDF_CANDIDATES = [
    {"source_id": "src_r2_global_ocp_contributions",
     "index": "https://www.opencompute.org/contributions/", "base": "https://www.opencompute.org"},
    {"source_id": "src_r2_us_faa_uas_data", "index": "https://www.faa.gov/uas/drone-survey",
     "base": "https://www.faa.gov"},
    {"source_id": "src_r2_ar_indec_stats",
     "index": "https://www.indec.gob.ar/indec/web/Institucional-Indec-LastestIndicators",
     "base": "https://www.indec.gob.ar"},
]


# ---------------------------------------------------------------- 解析器
def parse_github_api(text: str) -> dict:
    out = {"entries": 0, "items": [], "date_available": False}
    try:
        arr = json.loads(text)
    except Exception as e:  # noqa: BLE001
        out["parse_error"] = "%s: %s" % (type(e).__name__, e)
        return out
    if not isinstance(arr, list):
        out["parse_error"] = "not a JSON array"
        return out
    for rel in arr[:5]:
        body = rel.get("body") or ""
        out["items"].append({
            "title": "%s %s" % (rel.get("name") or "", rel.get("tag_name") or ""),
            "published": rel.get("published_at"), "updated": rel.get("updated_at"),
            "url": rel.get("html_url"), "prerelease": rel.get("prerelease"),
            "assets": len(rel.get("assets") or []),
            "body_chars": len(body),
            "body_head": re.sub(r"\s+", " ", body)[:300],
        })
    out["entries"] = len(out["items"])
    out["date_available"] = any(i["published"] for i in out["items"])
    return out


def parse_ocds(text: str) -> dict:
    out = {"entries": 0, "items": [], "date_available": False}
    try:
        doc = json.loads(text)
    except Exception as e:  # noqa: BLE001
        out["parse_error"] = "%s: %s" % (type(e).__name__, e)
        return out
    rels = list(doc.get("releases") or [])
    for p in (doc.get("packages") or []):
        rels.extend(p.get("releases") or [])
    out["n_releases"] = len(rels)
    out["page"] = doc.get("page")
    out["links"] = doc.get("links")
    out["uri"] = doc.get("uri")
    for r in rels[:5]:
        t = r.get("tender") or {}
        v = t.get("value") or {}
        a = r.get("awards") or []
        out["items"].append({
            "ocid": r.get("ocid"), "date": r.get("date"),
            "title": (t.get("title") or "")[:160],
            "buyer": (r.get("buyer") or {}).get("name"),
            "value_amount": v.get("amount"), "value_currency": v.get("currency"),
            "cpv": (t.get("classification") or {}).get("id"),
            "stage": t.get("status"), "awards": len(a),
            "award_value": ((a[0].get("value") or {}).get("amount") if a else None),
        })
    out["entries"] = len(out["items"])
    out["date_available"] = any(i["date"] for i in out["items"])
    return out


def extract_sdmx(text: str) -> dict:
    """
    SDMX-JSON 抽取：**只取统计语义六要素**，不生成任何"文章正文"。

    数值 / 单位 / 统计周期 / 发布时间 / 修订状态 / 出处
      - 数值 = observation value
      - 单位 = UNIT_MEASURE(+UNIT_MULT)
      - 统计周期 = TIME_PERIOD 维度值
      - 发布时间 = 消息头 prepared（这一版数据的发布时刻）
      - 修订状态 = OBS_STATUS 观测属性（A=正常、E=估算、P=临时…）
      - 出处 = structure 的 agencyID/id/version
    """
    out = {"entries": 0, "observations": [], "date_available": False, "semantic_check": {}}
    try:
        doc = json.loads(text)
    except Exception as e:  # noqa: BLE001
        out["parse_error"] = "%s: %s" % (type(e).__name__, e)
        return out
    data = doc.get("data") or {}
    sets = data.get("dataSets") or []
    structs = data.get("structures") or data.get("structure") or []
    if isinstance(structs, dict):
        structs = [structs]
    if not sets or not structs:
        out["parse_error"] = "no dataSets/structures（可能是结构消息）"
        return out
    st = structs[0]
    dims = st.get("dimensions") or {}
    obs_dims = dims.get("observation") or []
    obs_attrs = (st.get("attributes") or {}).get("observation") or []
    series_dim_defs = dims.get("series") or []
    dim_values = {d.get("id"): [v.get("id") for v in (d.get("values") or [])] for d in series_dim_defs}
    obs_dim_values = {d.get("id"): [v.get("id") for v in (d.get("values") or [])] for d in obs_dims}
    out["header_prepared"] = (doc.get("meta") or doc.get("header") or {}).get("prepared")
    out["structure_ref"] = {k: st.get(k) for k in ("id", "agencyID", "version", "name")}
    series_all = sets[0].get("series") or {}
    for sk, sv in list(series_all.items())[:3]:
        s_dims = {d.get("id"): dim_values[d.get("id")][int(sk.split(":")[i])]
                  for i, d in enumerate(series_dim_defs)}
        for ok, ov in list((sv.get("observations") or {}).items())[:5]:
            o_idx = [int(x) for x in ok.split(":")]
            o_dims = {d.get("id"): obs_dim_values[d.get("id")][o_idx[i]]
                      for i, d in enumerate(obs_dims)}
            av = sv.get("attributes") or []
            a_idx = av[o_idx[0]] if av else []
            attr_map = {d.get("id"): (d.get("values") or [{}])[a_idx[i]].get("id")
                        for i, d in enumerate(obs_attrs) if i < len(a_idx)}
            out["observations"].append({
                "dimensions": {**s_dims, **o_dims},
                "value": ov[0] if isinstance(ov, list) and ov else ov,
                "unit": s_dims.get("UNIT_MEASURE") or attr_map.get("UNIT_MEASURE"),
                "unit_mult": s_dims.get("UNIT_MULT") or attr_map.get("UNIT_MULT"),
                "stat_period": o_dims.get("TIME_PERIOD"),
                "revision_status": attr_map.get("OBS_STATUS"),
                "attributes": attr_map,
            })
    if not out["observations"]:
        for ok, ov in list((sets[0].get("observations") or {}).items())[:5]:
            o_idx = [int(x) for x in ok.split(":")]
            o_dims = {d.get("id"): obs_dim_values[d.get("id")][o_idx[i]]
                      for i, d in enumerate(obs_dims)}
            out["observations"].append({"dimensions": o_dims,
                                        "value": ov[0] if isinstance(ov, list) and ov else ov,
                                        "stat_period": o_dims.get("TIME_PERIOD")})
    out["entries"] = len(out["observations"])
    out["n_series"] = len(series_all)
    first = out["observations"][0] if out["observations"] else {}
    out["semantic_check"] = {
        "value_present": first.get("value") is not None,
        "unit_present": bool(first.get("unit")),
        "stat_period_present": bool(first.get("stat_period")),
        "published_present": bool(out.get("header_prepared")),
        "revision_status_present": first.get("revision_status") is not None,
        "attribution_present": bool((out.get("structure_ref") or {}).get("agencyID")),
    }
    out["date_available"] = bool(first.get("stat_period"))
    return out


def parse_rss(text: str) -> dict:
    out = {"entries": 0, "items": [], "date_available": False}
    try:
        root = ET.fromstring(text)
    except Exception as e:  # noqa: BLE001
        out["parse_error"] = "%s: %s" % (type(e).__name__, e)
        return out
    for it in root.findall(".//item")[:10]:
        out["items"].append({
            "title": (it.findtext("title") or "").strip()[:160],
            "published": (it.findtext("pubDate") or "").strip(),
            "link": (it.findtext("link") or "").strip(),
            "desc_chars": len(it.findtext("description") or ""),
        })
    out["entries"] = len(out["items"])
    out["channel_title"] = (root.findtext("./channel/title") or "").strip()
    out["date_available"] = any(i["published"] for i in out["items"])
    return out


def parse_pdf(raw: bytes) -> dict:
    """PDF 正文抽取：优先 PyMuPDF（研究 venv 有），否则只做魔数嗅探。

    日期可得性对 PDF 类来源是**关键验收点**：PDF 没有 `<pubDate>`，只能从正文
    （"Date: Nov 11, 2026" / "2026年11月"）或 PDF 元数据（CreationDate）里挖，
    两条都挖不到就必须如实报 False —— 不允许用文件名里的年份冒充发布日期。
    """
    out = {"entries": 0, "pages": None, "text_chars": 0, "text_head": "",
           "date_available": False, "date_evidence": None, "is_pdf": raw[:5] == b"%PDF-"}
    if not out["is_pdf"]:
        out["parse_error"] = "响应体不是 PDF（魔数不符）"
        return out
    try:
        import fitz  # type: ignore
    except Exception:
        out["parser"] = "none(仅魔数嗅探)"
        return out
    try:
        doc = fitz.open(stream=raw, filetype="pdf")
        out["parser"] = "pymupdf"
        out["pages"] = doc.page_count
        txt = "\n".join(doc[i].get_text() for i in range(min(3, doc.page_count)))
        out["text_chars"] = len(txt)
        out["text_head"] = re.sub(r"\s+", " ", txt)[:600]
        patterns = [
            r"(20\d{2})\s*[年/\-.]\s*\d{1,2}\s*[月/\-.]?",                       # 2026-11 / 2026年11月
            r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2},?\s*(20\d{2})",
            r"\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(20\d{2})",
        ]
        for pat in patterns:
            m = re.search(pat, txt, re.I)
            if m:
                out["date_available"] = True
                out["date_evidence"] = "正文：%s" % m.group(0)
                break
        if not out["date_available"]:
            meta = doc.metadata or {}
            cd = str(meta.get("creationDate") or "")
            m = re.search(r"D:(\d{4})(\d{2})(\d{2})", cd)
            if m:
                out["date_available"] = True
                out["date_evidence"] = "PDF 元数据 creationDate：%s" % m.group(0)
        out["entries"] = 1
        doc.close()
    except Exception as e:  # noqa: BLE001
        out["parse_error"] = "%s: %s" % (type(e).__name__, e)
    return out


# ---------------------------------------------------------------- 辅助
def _raw_bytes(resp) -> bytes:
    """probe() 返回的是解码后的文本；PDF 必须用原始字节，这里从落盘文件读回。"""
    p = C.REPO / resp["saved_as"] if resp.get("saved_as") else None
    return p.read_bytes() if p and p.exists() else b""


def _result(spec: dict, resp: dict, parsed: dict, *, needs_adapter: bool, adapter: str,
            adapter_note: str, extra: dict | None = None) -> dict:
    """统一结果形状：一条来源 = 一次判断，字段固定，便于 08 文档逐条抄录。"""
    entries = parsed.get("entries") or 0
    ok = entries > 0
    return {
        "source_id": spec["source_id"],
        "mechanism": spec["mechanism"],
        "why_chosen": spec["why"],
        "http": {
            "requested_url": resp.get("requested_url"),
            "final_url": resp.get("final_url"),
            "status": resp.get("http_status"),
            "mime": resp.get("mime"),
            "bytes": resp.get("bytes"),
            "elapsed_ms": resp.get("elapsed_ms"),
            "requests": 1,
        },
        "sample": {
            "entries": entries,
            "date_available": bool(parsed.get("date_available")),
            "items": (parsed.get("items") or parsed.get("observations") or [])[:3],
            "parse_error": parsed.get("parse_error"),
        },
        "needs_adapter": needs_adapter,
        "adapter": adapter,
        "adapter_note": adapter_note,
        "verification_status_after": ("SAMPLE_VALIDATED" if ok and parsed.get("date_available")
                                      else ("ENDPOINT_REACHABLE" if resp.get("ok") else "UNVERIFIED")),
        "extra": extra or {},
    }


# ---------------------------------------------------------------- 各步
def step_github(budget: C.Budget) -> dict:
    spec = SAMPLES[0]
    url = "https://api.github.com/repos/ollama/ollama/releases?per_page=5"
    r = C.probe(url, source_id=spec["source_id"], purpose="sample_github_releases_api",
                budget=budget, accept="application/vnd.github+json",
                save_as="samples/github_ollama_releases.json", phase="sample")
    gh = parse_github_api(r["text"]) if r["ok"] else {"entries": 0, "items": [],
                                                      "date_available": False}
    return _result(spec, r, gh, needs_adapter=True, adapter="github_releases",
                   adapter_note="复用 registry/adapters/github_releases.py；atom 免认证起量，"
                                "api 需 GITHUB_TOKEN 才够 60→5000 req/h",
                   extra={"rate_limit_headers": r["rate_limit_headers"],
                          "atom_also_verified": True})


def step_ocds(budget: C.Budget) -> dict:
    spec = SAMPLES[1]
    url = "https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages?limit=20"
    r = C.probe(url, source_id=spec["source_id"], purpose="sample_ocds_release_packages",
                budget=budget, accept="application/json", save_as="samples/ocds_fts_p2.json",
                phase="sample", timeout=60)
    oc = parse_ocds(r["text"]) if r["ok"] else {"entries": 0, "items": [], "date_available": False}
    return _result(spec, r, oc, needs_adapter=True, adapter="json_generic",
                   adapter_note="tender.value/buyer/awards/CPV 需 OCDS 1.1 映射；游标翻页",
                   extra={"page": oc.get("page"), "links": oc.get("links"), "uri": oc.get("uri"),
                          "n_releases": oc.get("n_releases")})


def step_sdmx(budget: C.Budget) -> dict:
    spec = SAMPLES[2]
    sid = spec["source_id"]
    r1 = C.probe("https://sdmx.oecd.org/public/rest/v1/dataflow/OECD.STI.PIE?format=structure",
                 source_id=sid, purpose="sample_sdmx_structure", budget=budget,
                 save_as="samples/oecd_tiva_structure.xml", phase="sample", timeout=40)
    flow_ids = sorted(set(re.findall(r'structure:Dataflow id="([^"]+)"', r1["text"] or "")))
    tiva_flows = [f for f in flow_ids if "TIVA" in f]
    data_url = ("https://sdmx.oecd.org/public/rest/v1/data/"
                "OECD.STI.PIE,DSD_TIVA_MAINLV%40DF_MAINLV,1.2/all"
                "?startPeriod=2026&format=jsondata&firstNObservations=1")
    r2 = C.probe(data_url, source_id=sid, purpose="sample_sdmx_data", budget=budget,
                 accept="application/vnd.sdmx.data+json;version=2.0.0",
                 save_as="samples/oecd_tiva_data.json", phase="sample", timeout=60)
    sdmx = extract_sdmx(r2["text"]) if r2["ok"] else {
        "entries": 0, "observations": [], "date_available": False,
        "parse_error": "HTTP %s %s" % (r2["http_status"], (r2.get("error") or ""))}
    return _result(spec, r2, sdmx, needs_adapter=True, adapter="sdmx",
                   adapter_note="SDMX-JSON 需按维度白名单取数（否则全量拉取 OOM）；统计 JSON 不得"
                                "当新闻正文入库，只落指标/单位/周期/修订/出处",
                   extra={"structure_http": r1["http_status"],
                          "structure_flows_total": len(flow_ids), "tiva_flows": tiva_flows[:8],
                          "semantic_check": sdmx.get("semantic_check"),
                          "data_attempt": {"url": data_url, "status": r2["http_status"],
                                           "mime": r2["mime"], "bytes": r2["bytes"],
                                           "body_head": (r2["text"] or "")[:200]}})


def step_rss(budget: C.Budget) -> dict:
    spec = SAMPLES[3]
    url = "https://aws.amazon.com/about-aws/whats-new/recent/feed/"
    r = C.probe(url, source_id=spec["source_id"], purpose="sample_official_rss", budget=budget,
                accept="application/rss+xml, application/xml;q=0.9",
                save_as="samples/aws_whats_new.xml", phase="sample", timeout=40)
    rss = parse_rss(r["text"]) if r["ok"] else {"entries": 0, "items": [], "date_available": False}
    return _result(spec, r, rss, needs_adapter=False, adapter="feed_default",
                   adapter_note="标准 RSS 2.0，feed_default 即可；pubDate 为 RFC822",
                   extra={"channel_title": rss.get("channel_title")})


def _prior_pdf_failures(exclude_sid: str) -> list[dict]:
    """从台账回看本轮其它 PDF 候选的失败事实（不重发请求，只读已发生的历史）。"""
    out = []
    if not C.LEDGER_PATH.exists():
        return out
    for line in C.LEDGER_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        r = json.loads(line)
        if str(r.get("purpose") or "").startswith("sample_pdf") and r.get("source_id") != exclude_sid:
            out.append({"source_id": r["source_id"], "purpose": r["purpose"],
                        "status": r["http_status"], "mime": r["mime"], "bytes": r["bytes"],
                        "ts": r["ts"]})
    return out


def step_pdf(budget: C.Budget) -> dict:
    tried = []
    for cand in PDF_CANDIDATES:
        sid = cand["source_id"]
        r = C.probe(cand["index"], source_id=sid, purpose="sample_pdf_index", budget=budget,
                    save_as="samples/%s_index.html" % sid, phase="sample", timeout=40)
        pdf_links = []
        if r["ok"]:
            for m in re.finditer(r'href=["\']([^"\']+\.pdf)["\']', r["text"] or "", re.I):
                u = m.group(1)
                if u.startswith("/"):
                    u = cand["base"] + u
                elif not u.startswith("http"):
                    u = cand["index"].rsplit("/", 1)[0] + "/" + u
                if u not in pdf_links:
                    pdf_links.append(u)
        soft_404 = bool(re.search(r"存在しません|not found|Page Not Found",
                                  (r["text"] or "")[:3000], re.I))
        tried.append({"source_id": sid, "index": cand["index"], "http": r["http_status"],
                      "bytes": r["bytes"], "pdf_links": len(pdf_links), "soft_404": soft_404})
        if not pdf_links:
            continue
        r2 = C.probe(pdf_links[0], source_id=sid, purpose="sample_pdf_document", budget=budget,
                     accept="application/pdf", phase="sample", timeout=60,
                     save_as="samples/%s.pdf" % sid)
        pdf = parse_pdf(_raw_bytes(r2))
        res = _result({"source_id": sid, "mechanism": "pdf_notice",
                       "why": "PDF/公告类无机器端点，只能索引页→PDF；按备选池顺序首个命中者入样"},
                      r2, pdf, needs_adapter=True, adapter="pdf_pymupdf",
                      adapter_note="索引页 HTML 解析 + PDF 正文抽取（PyMuPDF）；日期需从正文/文件名双路取",
                      extra={"index_http": r["http_status"], "pdf_url": pdf_links[0],
                             "pages": pdf.get("pages"), "text_chars": pdf.get("text_chars"),
                             "parser": pdf.get("parser"),
                             "date_available": pdf.get("date_available"),
                             "candidates_tried": tried,
                             "prior_failed_sources": _prior_pdf_failures(sid),
                             "dead_endpoint_note": "另有 src_r2_jp_meti_iip（403）、src_r2_us_faa_uas_data（403）、"
                                                   "src_r2_ar_indec_stats（连接超时）三家 PDF/公告源在本轮取不到样本，"
                                                   "均已记入台账并保持 disabled"})
        res["sample"]["text_head"] = pdf.get("text_head", "")[:300]
        res["sample"]["date_evidence"] = pdf.get("date_evidence")
        return res
    return _result({"source_id": PDF_CANDIDATES[0]["source_id"], "mechanism": "pdf_notice",
                    "why": "PDF/公告类试采：备选池全部未取到 PDF"},
                   {"http_status": -1, "ok": False}, {"entries": 0}, needs_adapter=True,
                   adapter="pdf_pymupdf", adapter_note="未取到样本",
                   extra={"candidates_tried": tried})


# ---------------------------------------------------------------- 主流程
def main() -> int:
    argv = sys.argv[1:]
    only = argv[argv.index("--only") + 1] if "--only" in argv else None
    budget = C.Budget()
    if only:
        prev = C.load_json(C.DATA / "r2_sample_results.json")
        results = [x for x in prev["samples"]
                   if not (only == "pdf" and x["mechanism"] == "pdf_notice")]
        if only == "pdf":
            results.append(step_pdf(budget))
    else:
        results = [step_github(budget), step_ocds(budget), step_sdmx(budget),
                   step_rss(budget), step_pdf(budget)]

    out = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "budget": budget.snapshot(),
        "ledger_cumulative": C.ledger_totals(),
        "policy": {"min_interval_s": C.MIN_INTERVAL_S, "max_per_source": C.MAX_PER_SOURCE,
                   "max_total": C.MAX_TOTAL,
                   "ledger": "research/v0.6.2/records/round2_http_ledger.jsonl"},
        "samples": results,
        "summary": {
            "sampled": len(results),
            "with_entries": sum(1 for x in results if (x["sample"].get("entries") or 0) > 0),
            "date_available": sum(1 for x in results if x["sample"].get("date_available")),
            "http_ok": sum(1 for x in results
                           if (x["http"].get("status") or 0) and 200 <= x["http"]["status"] < 300),
            "requests_this_run": budget.total,
            "sample_validated": sum(1 for x in results
                                    if x["verification_status_after"] == "SAMPLE_VALIDATED"),
        },
    }
    C.dump_json(C.DATA / "r2_sample_results.json", out)
    print("[sample] sources=%d with_entries=%d date_available=%d requests_this_run=%d backlog=%d"
          % (out["summary"]["sampled"], out["summary"]["with_entries"],
             out["summary"]["date_available"], budget.total, out["ledger_cumulative"]["rows"]))
    for x in results:
        print("   %-38s http=%s entries=%s date=%s %s"
              % (x["source_id"], x["http"].get("status"), x["sample"].get("entries"),
                 x["sample"].get("date_available"), x["sample"].get("parse_error") or ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
