"""
render_probe.py — S7（JS 渲染页）实验：静态 HTML vs 浏览器执行 JS 后的对比。

做三件事（全部记录到 records/stage_d_render.json）：
  1. 用 Playwright(chromium headless shell) 打开页面，等 networkidle，抓渲染后 DOM 存 corpus/rendered/<id>.html；
  2. 记录：静态可见文本长度 / 渲染后可见文本长度 / 增量、耗时（秒）、浏览器进程树峰值 RSS（psutil）；
  3. 用与 probe_gold 相同的启发式，从渲染后 DOM 里挑候选正文容器（供人工定 gold 选择器）。

礼貌性：同一主机两次加载之间 ≥2s，串行执行，单页超时 45s。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import corpus_lib as L  # noqa: E402

from bs4 import BeautifulSoup  # noqa: E402

RENDERED = L.CORPUS / "rendered"
RENDERED.mkdir(parents=True, exist_ok=True)
OUT = L.RECORDS / "stage_d_render.json"

DROP = ("script", "style", "noscript", "svg", "template", "nav", "footer", "header",
        "aside", "form", "iframe", "button", "select", "input")


def visible_text(html: str) -> str:
    soup = BeautifulSoup(html, "lxml")
    for t in soup.find_all(DROP):
        t.decompose()
    body = soup.find("body") or soup
    return re.sub(r"\s+", " ", body.get_text(" ", strip=True)).strip()


def css_path(el) -> str:
    parts, cur = [], el
    while cur is not None and getattr(cur, "name", None) not in (None, "[document]", "html"):
        name = cur.name
        if cur.get("id"):
            parts.append("%s#%s" % (name, cur["id"]))
            break
        cls = [c for c in (cur.get("class") or []) if re.match(r"^[A-Za-z_][\w-]*$", c)][:2]
        parts.append(name + ("." + ".".join(cls) if cls else ""))
        cur = cur.parent
        if len(parts) >= 6:
            break
    return " > ".join(reversed(parts))


def top_containers(html: str, top: int = 3) -> list[dict]:
    soup = BeautifulSoup(html, "lxml")
    for t in soup.find_all(DROP):
        t.decompose()
    out = []
    for el in soup.find_all(["article", "div", "section", "main"]):
        ps = el.find_all("p")
        if len(ps) < 2:
            continue
        chars = sum(len(p.get_text(" ", strip=True)) for p in ps)
        if chars < 200:
            continue
        txt = len(el.get_text(" ", strip=True)) or 1
        ld = sum(len(a.get_text(" ", strip=True)) for a in el.find_all("a")) / txt
        if ld > 0.35:
            continue
        sample = " | ".join([l for l in el.get_text("\n", strip=True).splitlines() if l.strip()][:2])
        out.append({"selector": css_path(el), "chars": chars, "link_density": round(ld, 3),
                    "sample": sample[:200]})
    out.sort(key=lambda x: -x["chars"])
    return out[:top]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids", default="")
    ap.add_argument("--timeout", type=int, default=45000)
    args = ap.parse_args()

    import psutil
    from playwright.sync_api import sync_playwright

    manifest = L.load_manifest()
    by_id = {d["id"]: d for d in manifest["docs"]}
    ids = [x.strip() for x in args.ids.split(",") if x.strip()] or \
        [d["id"] for d in manifest["docs"] if d.get("stratum") == "S7"]
    prev = {}
    if OUT.exists():
        prev = {r["id"]: r for r in json.loads(OUT.read_text(encoding="utf-8"))["rows"]}

    rows = []
    last_host_hit: dict[str, float] = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--disable-dev-shm-usage"])
        ctx = browser.new_context(user_agent=L.CLIENT.ua, locale="en-US",
                                  viewport={"width": 1366, "height": 900})
        page = ctx.new_page()
        for did in ids:
            d = by_id.get(did)
            if not d or not d.get("snapshot"):
                print("skip %s (no snapshot)" % did)
                continue
            url = d["final_url"] or d["url"]
            host = url.split("/")[2]
            wait = 2.0 - (time.monotonic() - last_host_hit.get(host, 0.0))
            if wait > 0:
                time.sleep(wait)
            t0 = time.monotonic()
            rss0 = _rss_tree(browser)
            status = None
            err = None
            html = ""
            try:
                resp = page.goto(url, wait_until="networkidle", timeout=args.timeout)
                status = resp.status if resp else None
                html = page.content()
            except Exception as exc:  # noqa: BLE001
                err = "%s: %s" % (type(exc).__name__, str(exc)[:200])
                try:
                    html = page.content()
                except Exception:  # noqa: BLE001
                    html = ""
            elapsed = time.monotonic() - t0
            rss1 = _rss_tree(browser)
            last_host_hit[host] = time.monotonic()

            static_text = visible_text(L.snapshot_text(d))
            rend_text = visible_text(html) if html else ""
            (RENDERED / (did + ".html")).write_text(html or "", encoding="utf-8")
            row = {
                "id": did,
                "url": url,
                "http_status": status,
                "error": err,
                "static_vis_chars": len(static_text),
                "rendered_vis_chars": len(rend_text),
                "delta_chars": len(rend_text) - len(static_text),
                "growth_x": round(len(rend_text) / max(1, len(static_text)), 2),
                "render_seconds": round(elapsed, 2),
                "browser_rss_delta_mb": round(max(0.0, (rss1 - rss0) / (1024 * 1024)), 1),
                "browser_rss_peak_mb": round(rss1 / (1024 * 1024), 1),
                "rendered_html_bytes": len(html.encode("utf-8")) if html else 0,
                "gold_candidates": top_containers(html) if html else [],
                "static_sample": static_text[:200],
                "rendered_sample": rend_text[:300],
            }
            prev[did] = row
            print("[%s] static=%d rendered=%d (x%.2f) %.1fs rss_delta=%.1fMB status=%s err=%s"
                  % (did, row["static_vis_chars"], row["rendered_vis_chars"], row["growth_x"],
                     row["render_seconds"], row["browser_rss_delta_mb"], status, err))
            for c in row["gold_candidates"]:
                print("    cand chars=%5d ld=%.2f %s" % (c["chars"], c["link_density"], c["selector"]))
                print("         | %s" % c["sample"][:150])
        browser.close()

    rows = list(prev.values())
    out = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "engine": "playwright chromium headless shell; wait_until=networkidle; viewport 1366x900",
        "rows": rows,
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\nwrote %s (%d rows)" % (OUT, len(rows)))
    return 0


def _rss_tree(browser) -> int:
    """浏览器所有子进程 RSS 之和（字节）。"""
    import psutil
    try:
        pids = set()
        for p in psutil.process_iter(["pid", "name", "cmdline"]):
            try:
                cl = " ".join(p.info.get("cmdline") or [])
            except Exception:  # noqa: BLE001
                continue
            if "headless_shell" in cl or "chromium" in cl or "chrome" in cl:
                pids.add(p.pid)
        total = 0
        for pid in pids:
            try:
                total += psutil.Process(pid).memory_info().rss
            except Exception:  # noqa: BLE001
                pass
        return total
    except Exception:  # noqa: BLE001
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
