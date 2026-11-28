#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ai_eval.py —— 真实模型接入探测与质量评测（v0.2.1 §04）

做三件事：
  1. **探测**：对候选 base_url 逐个请求 /models，判断是否可达、是否需要密钥、有哪些模型；
  2. **配置**：给出可直接粘贴的 .env 片段（不写入密钥）；
  3. **评测**（有密钥时）：用 ≥30 条真实采集内容跑分层流水线，产出可核对的指标：
        JSON 稳定性 / 数字与日期保真度 / 分类准确率（对 benchmark 参考答案）/
        摘要忠实度（数字不凭空出现）/ 响应时间 / token 与成本。

没有密钥时：只输出探测结论与阻塞说明，**不生成任何伪造的评测结果**。

用法：
  python scripts/ai_eval.py --probe
  python scripts/ai_eval.py --probe --base http://127.0.0.1:7863/v1
  python scripts/ai_eval.py --eval --limit 30          # 需要 IW_AI_API_KEY
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import httpx                                     # noqa: E402

OUT = ROOT / "evidence" / "v0.2.2"

# v0.2.3：**不再有候选列表**。
# v0.2.1 把 api.openai.com 放进候选 → 会把 Bearer 发给第三方；
# v0.2.2 改成"本机白名单循环探测 4 个端口" → 仍会把密钥发给用户没有指定的本机服务。
# 现在只认用户配置的 IW_AI_BASE_URL 这一个地址；要探测别的地址必须显式 --base，
# 且非本机地址还要再显式 --allow-remote。
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}


def host_is_local(url: str) -> bool:
    """判断是否本机/私网地址；只有这类地址才允许携带 API Key。"""
    import ipaddress
    import socket
    from urllib.parse import urlparse
    try:
        host = (urlparse(url).hostname or "").strip().lower()
    except ValueError:
        return False
    if not host:
        return False
    if host in LOCAL_HOSTS:
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_loopback or ip.is_private or ip.is_link_local
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            continue
        if not (ip.is_loopback or ip.is_private):
            return False
    return True


def _mask(k: str | None) -> str:
    if not k:
        return "(未设置)"
    return k[:4] + "…" + k[-2:] if len(k) > 8 else "(短)"


def probe_one(base: str, key: str | None, *, allow_remote: bool = False) -> dict:
    base = base.rstrip("/")
    url = base + "/models"
    # 安全闸门：非本机地址默认**不发送**任何凭据
    may_send = bool(key) and (allow_remote or host_is_local(base))
    headers = {"Authorization": "Bearer %s" % key} if may_send else {}
    withheld = bool(key) and not may_send
    t0 = time.time()
    try:
        with httpx.Client(timeout=10) as c:
            r = c.get(url, headers=headers)
        ms = int((time.time() - t0) * 1000)
        body = r.text[:600]
        ok = r.status_code == 200
        models = []
        if ok:
            try:
                data = r.json()
                items = data.get("data") or data.get("models") or []
                models = [m.get("id") or m.get("name") for m in items if isinstance(m, dict)][:40]
            except json.JSONDecodeError:
                pass
        return {"base": base, "status": r.status_code, "ok": ok, "latency_ms": ms,
                "models": models, "body": body, "credentials_sent": may_send,
                "credentials_withheld": withheld,
                "needs_key": r.status_code in (401, 403),
                "error": None if ok else ("需要有效的 API 密钥" if r.status_code in (401, 403)
                                          else body[:200])}
    except Exception as e:  # noqa: BLE001
        return {"base": base, "status": None, "ok": False,
                "latency_ms": int((time.time() - t0) * 1000),
                "models": [], "credentials_sent": may_send,
                "credentials_withheld": withheld,
                "needs_key": None, "error": str(e)[:200]}


def probe(base: str | None = None, *, allow_remote: bool = False) -> dict:
    """只探测**一个**地址：默认是用户配置的 IW_AI_BASE_URL。

    - 没有候选列表、没有自动发现、没有对多个服务广播凭据；
    - 传入 `base` 覆盖时必须与配置不同 → 视为"用户显式指定"，仍按本机/远程规则决定是否带凭据。
    """
    from app.config import settings
    key = settings.ai_api_key or None
    configured = (settings.ai_base_url or "").rstrip("/")
    target = (base or configured).rstrip("/")
    targets = [target] if target else []
    results = [probe_one(b, key, allow_remote=allow_remote) for b in targets if b]
    sent_to = [r["base"] for r in results if r.get("credentials_sent")]
    reachable = [r for r in results if r["status"] is not None]
    usable = [r for r in results if r["ok"] and r["models"]]
    out = {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "api_key_present": bool(key), "api_key_masked": _mask(key),
        "current_base_url": settings.ai_base_url,
        "targets_probed": targets,
        "policy": "仅探测 IW_AI_BASE_URL 指定的单一地址；不存在候选列表",
        "results": results,
        "reachable_count": len(reachable), "usable_count": len(usable),
        "credential_policy": ("仅本机/私网地址携带 API Key；远程地址需 --allow-remote 显式开启"
                             if not allow_remote else "已允许远程地址携带凭据（--allow-remote）"),
        "credentials_sent_to": sent_to,
        "diagnosis": None, "how_to_configure": None,
    }
    if usable:
        out["diagnosis"] = "可用：%s 返回 %d 个模型" % (usable[0]["base"], len(usable[0]["models"]))
        out["how_to_configure"] = (
            "在 .env 中设置：\nIW_AI_ENABLED=true\nIW_AI_BASE_URL=%s\nIW_AI_API_KEY=<你的密钥>\n"
            "IW_AI_MODEL_CLASSIFY=%s\nIW_AI_MODEL_SCORE=%s\n"
            % (usable[0]["base"], usable[0]["models"][0], usable[0]["models"][0]))
    elif any(r["needs_key"] for r in reachable):
        r = next(r for r in reachable if r["needs_key"])
        out["diagnosis"] = ("服务可达但拒绝访问（HTTP %s）：需要有效 API 密钥才能列出模型。"
                            % r["status"])
        out["how_to_configure"] = (
            "1) 确认本地反代服务的 API Key（通常在它的管理界面/启动配置里）；\n"
            "2) 在项目根目录 .env 写入：\n"
            "   IW_AI_ENABLED=true\n   IW_AI_BASE_URL=%s\n   IW_AI_API_KEY=<key>\n"
            "3) 重启后端后运行：python scripts/ai_eval.py --eval --limit 30\n"
            "4) 也可用环境变量覆盖（IW_AI_* 优先于 .env）" % r["base"])
    elif reachable:
        out["diagnosis"] = "服务可达但未返回模型列表：%s" % (reachable[0].get("error") or "")
    else:
        out["diagnosis"] = "所有候选地址均不可达（网络/服务未启动）"
        out["how_to_configure"] = "启动本地 OpenAI 兼容服务，并在 .env 设置 IW_AI_BASE_URL"
    return out


# ---------------------------------------------------------------- 评测（需密钥）
NUM_RE = re.compile(r"\d+(?:[.,]\d+)?%?")


def _numbers(text: str) -> set[str]:
    return {n.strip(".,%") for n in NUM_RE.findall(text or "") if len(n.strip(".,%")) >= 1}


def _load_ref() -> dict[int, dict]:
    p = OUT / "benchmark_set.json"
    if not p.exists():
        return {}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return {i["article_id"]: i for i in d.get("items", [])}


def evaluate(limit: int = 30, level: int = 2, allow_remote: bool = False) -> dict:
    from app.analysis import pipeline
    from app.analysis.client import usage_snapshot
    from app.db import raw_connect
    from app.services.settings_service import ai_runtime_config

    cfg = ai_runtime_config()
    if not cfg["configured"]:
        return {"ok": False, "reason": "AI_NOT_CONFIGURED",
                "message": "未配置 IW_AI_API_KEY，未执行评测（不生成伪造结果）",
                "probe": probe()}
    if not (allow_remote or host_is_local(cfg["base_url"])):
        return {"ok": False, "reason": "REMOTE_BASE_BLOCKED",
                "message": "IW_AI_BASE_URL 指向非本地地址（%s）。为避免凭据外发，"
                           "已拒绝评测；确认要连接远程服务请加 --allow-remote。"
                           % cfg["base_url"]}
    ref = _load_ref()
    con = raw_connect()
    try:
        rows = con.execute("""
            SELECT a.article_id, a.original_title, a.clean_content, a.source_tier,
                   a.primary_domain, a.content_kind, a.value_tier, a.original_language,
                   a.published_at
            FROM articles a WHERE a.duplicate_of IS NULL AND a.extraction_status != 'failed'
            ORDER BY COALESCE(a.global_importance,0) DESC, a.collected_at DESC LIMIT ?
        """, (limit,)).fetchall()
    finally:
        con.close()

    results, errors = [], []
    for r in rows:
        aid = r["article_id"]
        t0 = time.time()
        res = pipeline.analyze_article(aid, level=level)
        dt = int((time.time() - t0) * 1000)
        if not res.get("ok"):
            errors.append({"article_id": aid, "reason": res.get("reason"),
                           "error": res.get("error") or res.get("message")})
            continue
        con = raw_connect()
        try:
            row = con.execute("""SELECT title_zh, summary_zh, primary_domain, content_kind,
                                        value_tier FROM articles WHERE article_id=?""",
                              (aid,)).fetchone()
            an = con.execute("""SELECT key_facts, why_matters, score_reason, tokens_in,
                                       tokens_out, cost_usd, model
                                FROM article_analysis WHERE article_id=?
                                ORDER BY analyzed_at DESC LIMIT 1""", (aid,)).fetchone()
        finally:
            con.close()
        src_nums = _numbers((r["original_title"] or "") + (r["clean_content"] or ""))
        tz = row["title_zh"] or ""
        facts = json.loads(an["key_facts"]) if an and an["key_facts"] else []
        summ = row["summary_zh"] or ""
        gen_nums = _numbers(" ".join([summ] + [str(f) for f in facts]))
        ref_item = ref.get(aid) or {}
        results.append({
            "article_id": aid,
            "title": r["original_title"], "title_zh": tz,
            "summary_zh": summ, "key_facts": facts,
            "model": an["model"] if an else None,
            "domain_system": row["primary_domain"], "domain_ref": ref_item.get("ref_domain"),
            "kind_system": row["content_kind"], "kind_ref": ref_item.get("ref_content_kind"),
            "tier_system": row["value_tier"], "tier_ref": ref_item.get("ref_value_tier"),
            "lang": r["original_language"],
            "numbers_invented": sorted(gen_nums - src_nums)[:5],
            "numbers_total": len(gen_nums),
            "has_title_zh": bool(tz),
            "latency_ms": dt,
            "tokens_in": an["tokens_in"] if an else None,
            "tokens_out": an["tokens_out"] if an else None,
            "cost_usd": an["cost_usd"] if an else None,
        })

    def rate(key_sys: str, key_ref: str) -> float | None:
        pairs = [(x[key_sys], x[key_ref]) for x in results if x.get(key_ref)]
        if not pairs:
            return None
        return round(100.0 * sum(1 for a, b in pairs if a == b) / len(pairs), 1)

    invented = [x for x in results if x["numbers_invented"]]
    lat = [x["latency_ms"] for x in results] or [0]
    tok_in = [x["tokens_in"] or 0 for x in results]
    tok_out = [x["tokens_out"] or 0 for x in results]
    cost = [x["cost_usd"] or 0 for x in results]
    summary = {
        "ok": True, "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "model_config": cfg["models"], "level": level,
        "samples": len(results), "errors": len(errors),
        "json_stability": round(100.0 * len(results) / max(1, len(results) + len(errors)), 1),
        "title_zh_rate": round(100.0 * sum(1 for x in results if x["has_title_zh"])
                               / max(1, len(results)), 1),
        "domain_accuracy": rate("domain_system", "domain_ref"),
        "content_kind_accuracy": rate("kind_system", "kind_ref"),
        "tier_accuracy": rate("tier_system", "tier_ref"),
        "numbers_invented_rate": round(100.0 * len(invented) / max(1, len(results)), 1),
        "latency_ms_p50": int(statistics.median(lat)),
        "latency_ms_max": max(lat),
        "avg_tokens_in": round(statistics.mean(tok_in), 1),
        "avg_tokens_out": round(statistics.mean(tok_out), 1),
        "avg_cost_usd_per_article": round(statistics.mean(cost), 6),
        "usage": usage_snapshot(),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "ai_eval_results.json").write_text(
        json.dumps({"summary": summary, "items": results, "errors": errors},
                   ensure_ascii=False, indent=1), encoding="utf-8")
    return summary


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--eval", action="store_true")
    ap.add_argument("--base")
    ap.add_argument("--limit", type=int, default=30)
    ap.add_argument("--level", type=int, default=2)
    ap.add_argument("--allow-remote", action="store_true",
                    help="允许向非本机地址发送 API Key（默认禁止）")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    if a.probe or not a.eval:
        p = probe(a.base, allow_remote=a.allow_remote)
        (OUT / "ai_probe.json").write_text(json.dumps(p, ensure_ascii=False, indent=1),
                                           encoding="utf-8")
        print(json.dumps({k: p[k] for k in ("current_base_url", "api_key_present",
                                            "usable_count", "credential_policy",
                                            "credentials_sent_to", "diagnosis")},
                         ensure_ascii=False, indent=1))
        for r in p["results"]:
            print("  %-32s status=%-4s models=%s" % (r["base"], r["status"],
                                                     len(r["models"]) if r["models"] else "-"))
        print("\n如何配置：\n" + (p["how_to_configure"] or ""))
        print("\n结果：", OUT / "ai_probe.json")
    if a.eval:
        s = evaluate(limit=a.limit, level=a.level, allow_remote=a.allow_remote)
        print(json.dumps(s, ensure_ascii=False, indent=1)[:1500])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
