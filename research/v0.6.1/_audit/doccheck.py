"""Task 6: verify doc-claimed file:line locations actually contain what the doc says."""
import sys, os
sys.stdout.reconfigure(encoding='utf-8')
R = r"E:\Work\search\information-workbench"
CLAIMS = [
 ("04", "SDMX uses_html_extractor=False", "backend/app/registry/adapters/sdmx.py", 874, 878),
 ("04", "html 拒绝 SDMX / SDMX_REQUIRES_ADAPTER", "backend/app/registry/adapters/html.py", 48, 52),
 ("04", "looks_like_sdmx 排除 doctype html", "backend/app/registry/adapters/sdmx.py", 238, 242),
 ("04", "json_generic cursor 分页实现", "backend/app/registry/adapters/json_generic.py", 714, 756),
 ("04", "test adapters 合成 changelog 页", "backend/tests/test_v06_1_adapters.py", 347, 362),
 ("04", "test adapters 语料缺失 skip", "backend/tests/test_v06_1_adapters.py", 34, 40),
 ("04", "service.SOURCE_KINDS", "backend/app/registry/service.py", 32, 56),
 ("05", "fetch 流式 512KiB 截断", "backend/app/registry/fetch.py", 812, 840),
 ("05", "pdf 解压炸弹上限", "backend/app/registry/adapters/pdf.py", 165, 183),
 ("05", "probe_service redact", "backend/app/registry/probe_service.py", 148, 205),
 ("05", "guards redact_url", "backend/app/registry/guards.py", 342, 354),
 ("05", "guards js 默认禁用", "backend/app/registry/guards.py", 79, 90),
 ("05", "guards check_mime", "backend/app/registry/guards.py", 216, 284),
 ("05", "fetch pin_url", "backend/app/registry/fetch.py", 210, 244),
 ("05", "fetch PinnedTransport", "backend/app/registry/fetch.py", 246, 269),
 ("05", "test security drip 夹具", "backend/tests/test_v06_1_security.py", 109, 123),
 ("05", "probe_service JS_RENDER_DISABLED", "backend/app/registry/probe_service.py", 447, 461),
 ("05", "service.py backoff naive/aware", "backend/app/registry/service.py", 277, 283),
 ("05", "import_service 分片提交", "backend/app/registry/import_service.py", 945, 988),
 ("05", "main.py Origin 白名单", "backend/app/main.py", 56, 72),
]
for doc, claim, f, a, b in CLAIMS:
    p = os.path.join(R, f.replace("/", os.sep))
    ok = os.path.exists(p)
    print("="*78)
    print(f"[doc {doc}] {claim}\n  -> {f}:{a}-{b}  exists={ok}")
    if not ok:
        continue
    lines = open(p, encoding="utf-8").read().splitlines()
    lo, hi = max(1, a - 1), min(len(lines), b + 1)
    for i in range(lo, hi + 1):
        print(f"   {i:4d}| {lines[i-1][:150]}")
