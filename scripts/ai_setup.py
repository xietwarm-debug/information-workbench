#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ai_setup.py —— 本地把 AI 接通（不写入任何密钥到日志/报告）

做的事：
  1. 从项目 .env / 环境变量读取 IW_AI_*（凭据来源只有这一处）；
  2. **只对本机地址**探测 {base}/models（绝不把 Key 发给外部主机）；
  3. 把数据库里的开关 ai.enabled 打开，并设置预算（tokens / credits）；
  4. 打印可用模型与推荐分工，可用 --apply-models 写回 .env。

用法：
  python scripts/ai_setup.py --probe
  python scripts/ai_setup.py --enable --budget-credits 500
  python scripts/ai_setup.py --probe --apply-models classify=cn:deepseek-v4-flash score=cn:deepseek-v4-pro
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import socket
import sys
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import httpx  # noqa: E402

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}


def host_is_local(base_url: str) -> bool:
    """只有回环/私网地址才允许携带凭据；域名会做一次解析后判断。"""
    try:
        host = (urlparse(base_url).hostname or "").strip().lower()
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


settings_probe = type("P", (), {"allow_remote": False})()


def probe(base_url: str) -> dict:
    from app.config import settings
    key = settings.ai_api_key
    out = {"base_url": base_url, "key_present": bool(key),
           "credentials_sent": False, "models": [], "status": None, "error": None}
    if not key:
        out["error"] = "IW_AI_API_KEY 为空：请在 .env 里填写"
        return out
    if not host_is_local(base_url) and not getattr(settings_probe, "allow_remote", False):
        out["error"] = ("拒绝把 API Key 发往非本地地址（%s）。"
                        "若你确实配置了远程服务，请显式加 --allow-remote。" % base_url)
        return out
    try:
        r = httpx.get(base_url.rstrip("/") + "/models",
                      headers={"Authorization": "Bearer " + key}, timeout=15)
        out["status"] = r.status_code
        out["credentials_sent"] = True
        if r.status_code == 200:
            items = (r.json().get("data") or [])
            out["models"] = [{"id": m.get("id"), "name": m.get("name"),
                              "credits": m.get("credits"),
                              "reasoning": bool(m.get("only_reasoning"))} for m in items]
        else:
            out["error"] = "HTTP %s: %s" % (r.status_code, r.text[:200])
    except Exception as e:  # noqa: BLE001
        out["error"] = "%s: %s" % (type(e).__name__, str(e)[:200])
    return out


def enable(budget_credits: float | None, budget_usd: float | None) -> dict:
    from app.db import session_scope
    from app.models import AppSetting
    with session_scope() as s:
        row = s.query(AppSetting).filter(AppSetting.key == "ai").first()
        cur = dict(row.value or {}) if row else {}
        cur["enabled"] = True
        if budget_credits is not None:
            cur["daily_credit_limit"] = float(budget_credits)
        if budget_usd is not None:
            cur["daily_cost_limit_usd"] = float(budget_usd)
        if row is None:
            s.add(AppSetting(key="ai", value=cur))
        else:
            row.value = cur
        s.commit()
        return {"ai_setting": cur}


def apply_models(pairs: list[str]) -> dict:
    env_path = ROOT / ".env"
    lines = env_path.read_text(encoding="utf-8").splitlines()
    mapping = {}
    for p in pairs:
        k, _, v = p.partition("=")
        if k and v:
            mapping["IW_AI_MODEL_" + k.strip().upper()] = v.strip()
    out, seen = [], set()
    for ln in lines:
        key = ln.split("=", 1)[0].strip()
        if key in mapping:
            out.append("%s=%s" % (key, mapping[key]))
            seen.add(key)
            continue
        out.append(ln)
    for k, v in mapping.items():
        if k not in seen:
            out.append("%s=%s" % (k, v))
    env_path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return {"updated": mapping}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--enable", action="store_true")
    ap.add_argument("--budget-credits", type=float, default=None)
    ap.add_argument("--budget-usd", type=float, default=None)
    ap.add_argument("--apply-models", nargs="*")
    ap.add_argument("--allow-remote", action="store_true",
                    help="允许向非本机地址发送 API Key（默认禁止）")
    a = ap.parse_args()
    settings_probe.allow_remote = bool(a.allow_remote)
    from app.config import settings
    result: dict = {"base_url": settings.ai_base_url}
    if a.probe or not (a.enable or a.apply_models):
        result["probe"] = probe(settings.ai_base_url)
        p = result["probe"]
        print("base_url          :", p["base_url"])
        print("key_present       :", p["key_present"])
        print("credentials_sent  :", p["credentials_sent"])
        print("status            :", p["status"])
        print("models            :", len(p["models"]))
        for m in p["models"]:
            print("   %-34s %-22s credits=%s reasoning=%s"
                  % (m["id"], (m["name"] or "")[:22], m["credits"], m["reasoning"]))
        if p["error"]:
            print("error             :", p["error"])
    if a.enable:
        result["enable"] = enable(a.budget_credits, a.budget_usd)
        print("db setting        :", json.dumps(result["enable"]["ai_setting"], ensure_ascii=False))
    if a.apply_models:
        result["models"] = apply_models(a.apply_models)
        print("env models        :", json.dumps(result["models"], ensure_ascii=False))
    out = ROOT / "evidence" / "v0.2.2"
    out.mkdir(parents=True, exist_ok=True)
    (out / "ai_setup.json").write_text(json.dumps(result, ensure_ascii=False, indent=1),
                                       encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
