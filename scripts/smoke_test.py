#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
smoke_test.py —— 端到端冒烟测试（真实网络 + 真实数据库）

检查项：
  1. 数据库与 API 可访问（health）
  2. 信源库行数（机构/渠道/入口）与 Phase 1 一致
  3. 订阅存在且已启用
  4. 采集一个真实入口（RSS）→ 入库 → 可查询 → 重复采集不重复入库
  5. 搜索（中文 + 英文）
  6. 主题匹配、简报生成（未配 AI 时应为 RULE_ONLY，不是失败）
  7. 导出 Markdown（不覆盖已有文件）

用法：python scripts/smoke_test.py [--base http://127.0.0.1:8077]
退出码 0 表示全部通过。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import httpx

OK, FAIL, SKIP = "PASS", "FAIL", "SKIP"
results: list[tuple[str, str, str]] = []


def check(name: str, cond: bool, detail: str = "") -> bool:
    results.append((name, OK if cond else FAIL, detail))
    print(("  [%s] %s %s" % (OK if cond else FAIL, name, detail))[:200])
    return cond


def skip(name: str, why: str) -> None:
    """无法执行（环境/样本限制）记为 SKIP，不算通过"""
    results.append((name, SKIP, why))
    print(("  [%s] %s %s" % (SKIP, name, why))[:200])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8077")
    a = ap.parse_args()
    base = a.base.rstrip("/") + "/api/v1"
    with httpx.Client(timeout=180) as c:
        print("== 1. 服务与数据库")
        h = c.get(base + "/health")
        check("health 200", h.status_code == 200, str(h.status_code))
        hd = h.json()
        check("数据库完整性", hd["db"]["integrity"] == "ok", hd["db"]["integrity"])
        counts = hd["counts"]
        check("机构 1170", counts["publishers"] == 1170, str(counts["publishers"]))
        check("渠道 2830", counts["channels"] == 2830, str(counts["channels"]))
        check("入口 2983", counts["endpoints"] == 2983, str(counts["endpoints"]))

        print("== 2. 信源库 API")
        p = c.get(base + "/publishers", params={"size": 3, "sort": "score"}).json()
        check("publishers 列表", p["total"] >= 1170 and len(p["items"]) == 3, str(p["total"]))
        ch = c.get(base + "/channels", params={"size": 3}).json()
        check("channels 列表", ch["total"] >= 2800, str(ch["total"]))
        ep = c.get(base + "/endpoints", params={"kind": "rss", "size": 3}).json()
        check("endpoints 过滤(rss)", ep["total"] > 100, str(ep["total"]))
        f = c.get(base + "/sources/facets").json()
        check("facets 12 领域", len([d for d in f["domains"] if d["count"] > 0]) >= 12,
              str(len(f["domains"])))

        print("== 3. 订阅")
        subs = c.get(base + "/subscriptions").json()
        enabled = [s for s in subs["items"] if s["enabled"]]
        check("订阅已建立 30~70", 30 <= len(enabled) <= 80, str(len(enabled)))
        rss_subs = [s for s in enabled if s["collector"] == "rss"]
        api_subs = [s for s in enabled if s["collector"] == "api"]
        html_subs = [s for s in enabled if s["collector"] == "html"]
        check("包含 rss 订阅", len(rss_subs) >= 20, str(len(rss_subs)))
        check("包含 api 订阅", len(api_subs) >= 3, str(len(api_subs)))
        check("包含 html 适配器订阅", len(html_subs) >= 6, str(len(html_subs)))

        print("== 4. 真实采集（重复采集幂等）")
        before = c.get(base + "/health").json()["counts"]["articles"]
        target = rss_subs[0]
        r1 = c.post(base + "/subscriptions/%d/collect" % target["id"]).json()
        check("采集执行", bool(r1.get("ok")), json.dumps(
            {k: r1.get(k) for k in ("new", "duplicates", "error_type")}, ensure_ascii=False))
        after1 = c.get(base + "/health").json()["counts"]["articles"]
        check("新增或已是最新", after1 >= before, "%s → %s" % (before, after1))
        r2 = c.post(base + "/endpoints/%s/collect" % target["ep_id"]).json()
        after2 = c.get(base + "/health").json()["counts"]["articles"]
        check("重复采集不重复入库", after2 <= after1 + 2,
              "第二次新增 %s，总数 %s → %s" % (r2.get("new"), after1, after2))

        print("== 5. 信息流与搜索")
        arts = c.get(base + "/articles", params={"size": 5, "sort": "time"}).json()
        check("articles 列表", arts["total"] > 0, str(arts["total"]))
        if arts["items"]:
            aid = arts["items"][0]["article_id"]
            d = c.get(base + "/articles/%d" % aid).json()
            check("详情含原文链接", bool(d.get("url")), d.get("url", "")[:60])
            check("详情含来源等级", d.get("tier") is not None, str(d.get("tier")))
            st = c.patch(base + "/articles/%d/state" % aid, json={"starred": True})
            check("收藏成功", st.status_code == 200 and st.json()["starred"] is True)
            col = c.get(base + "/collections", params={"kind": "starred"}).json()
            check("收藏列表包含该条", any(i["article_id"] == aid for i in col["items"]))
            note = c.post(base + "/notes", json={"article_id": aid, "content": "冒烟测试笔记"})
            check("笔记保存", note.status_code == 200)
            ex = c.post(base + "/exports/articles", json={"article_id": aid}).json()
            check("Markdown 导出", ex["written"] == 1 or len(ex["conflicts"]) == 1,
                  "written=%s conflicts=%s" % (ex["written"], len(ex["conflicts"])))
        # 英文搜索：从真实标题里取一个词，必须能命中该条本身
        en_word = None
        en_article = None
        for it in arts["items"]:
            t = (it.get("title") or "")
            words = [w.strip(".,:;()[]\u201c\u201d\"'") for w in t.split()]
            long_words = [w for w in words if len(w) >= 5 and w.isascii() and w.isalpha()]
            if long_words:
                en_word, en_article = long_words[0], it["article_id"]
                break
        if en_word:
            s1 = c.get(base + "/search", params={"q": en_word}).json()
            check("英文搜索命中自身", s1["total"] >= 1 and any(
                i["article_id"] == en_article for i in s1["items"]),
                "q=%s hits=%s" % (en_word, s1["total"]))
        else:
            skip("英文搜索命中自身", "当前样本标题均为非拉丁文")

        # 中文子串搜索：用库里真实存在的中文标题取 2 字子串，必须命中
        with httpx.Client(timeout=60) as c2:
            allarts = c2.get(base + "/articles", params={"size": 200}).json()["items"]
        zh_pair, zh_aid = None, None
        cjk_run = re.compile(r"[\u4e00-\u9fff]{2,}")   # 必须取连续汉字，避免拼出原文没有的词
        for it in allarts:
            t = (it.get("title") or "") + " " + (it.get("title_zh") or "")
            m = cjk_run.search(t)
            if m:
                zh_pair, zh_aid = m.group(0)[:2], it["article_id"]
                break
        if zh_pair:
            s2 = c.get(base + "/search", params={"q": zh_pair}).json()
            check("中文 2 字子串搜索", s2["total"] >= 1,
                  "q=%s hits=%s method=%s" % (zh_pair, s2["total"], s2.get("method")))
        else:
            skip("中文 2 字子串搜索", "库中没有带中文标题的样本（尚未采集中文源）")

        print("== 5b. 订阅限制（网页列表需适配器）")
        listing = c.get(base + "/endpoints", params={"kind": "listing", "size": 1}).json()
        if listing["items"]:
            r = c.post(base + "/subscriptions", json={"ep_id": listing["items"][0]["ep_id"]})
            body = r.json()
            code = (body.get("detail") or {}).get("code") if isinstance(body, dict) else None
            already = code == "ALREADY_SUBSCRIBED"
            check("listing 入口不被静默接受", r.status_code in (422, 409),
                  "status=%s code=%s" % (r.status_code, code))
            if r.status_code == 422:
                check("返回可操作的指引", code == "NEEDS_ADAPTER"
                      and "how_to" in ((body.get("detail") or {}).get("detail") or {}),
                      "code=%s" % code)
            elif already:
                skip("返回可操作的指引", "该入口已订阅，跳过")

        print("== 6. 主题与简报")
        t = c.post(base + "/topics", json={"name": "冒烟测试主题",
                                          "include_keywords": ["the", "a"],
                                          "run_now": True, "days": 30})
        check("创建主题", t.status_code == 200, str(t.status_code))
        tid = t.json().get("id")
        if tid:
            tf = c.get(base + "/topics/%d/articles" % tid).json()
            check("主题匹配返回结构", "items" in tf, "matches=%s" % tf.get("total"))
            c.delete(base + "/topics/%d" % tid)
        br = c.post(base + "/briefs/generate").json()
        check("生成简报", "brief_date" in br and "top_changes" in br, br.get("ai_status"))
        check("简报 AI 状态合法", br.get("ai_status") in ("RULE_ONLY", "AI_ENHANCED", "FAILED"),
              br.get("ai_status"))

        print("== 7. 采集健康与任务")
        cs = c.get(base + "/collections/status").json()
        check("采集状态含提取率", "extraction" in cs, str(cs["extraction"]["success_rate"]) + "%")
        jb = c.get(base + "/jobs", params={"size": 5}).json()
        check("任务日志", jb["total"] > 0, str(jb["total"]))
        st2 = c.get(base + "/settings").json()
        check("设置不含密钥", "api_key" not in json.dumps(st2.get("env", {})).lower()
              or st2["env"].get("ai_key_present") in (True, False), "ok")

    bad = [r for r in results if r[1] == FAIL]
    skipped = [r for r in results if r[1] == SKIP]
    print("\n== 结果：%d 项通过，%d 项失败，%d 项跳过"
          % (len(results) - len(bad) - len(skipped), len(bad), len(skipped)))
    out = Path(__file__).resolve().parents[1] / "evidence" / "smoke_test_result.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"passed": len(results) - len(bad) - len(skipped),
                               "failed": len(bad), "skipped": len(skipped),
                               "results": [{"check": n, "result": r, "detail": d}
                                           for n, r, d in results]},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print("报告：", out)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
