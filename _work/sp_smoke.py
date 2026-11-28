# -*- coding: utf-8 -*-
"""冒烟测试：规范化 / 脱敏 / SSRF / 无 key 不发请求 / fetch_page。"""
import json
import sys

sys.path.insert(0, r"E:\Work\search\information-workbench\backend")

from app.research.providers import (  # noqa: E402
    SearchRequest, SearchRouter, fetch_page, check_url_allowed, normalize_url,
    redact, http_stats, reset_http_stats, default_providers,
)

print("== normalize_url ==")
cases = [
    "https://WWW.Gov.UK/government/x/?utm_source=a&utm_medium=b&id=3&utm_campaign=z",
    "https://example.com/path/",
    "https://example.com",
    "http://Example.COM:80/a/b/?b=2&a=1#frag",
]
for c in cases:
    print("  %-70s -> %s" % (c[:70], normalize_url(c)))

print("== redact ==")
print("  ", redact("key=sk-abc123456789zzz Authorization: Bearer tvly-abcdef123456"))
print("  ", redact("https://api.x.com/search?key=SECRETKEY123&q=1 X-API-KEY: 9f8e7d6c5b"))

print("== SSRF 防护 ==")
for u in ["http://localhost/x", "http://127.0.0.1/", "http://10.1.2.3/", "http://172.20.0.1/",
          "http://192.168.1.1/", "http://169.254.169.254/latest/meta-data/", "http://[::1]/",
          "file:///etc/passwd", "http://intranet/wiki", "http://metadata.google.internal/",
          "https://www.gov.uk/"]:
    ok, why = check_url_allowed(u)
    print("  %-45s allowed=%-5s %s" % (u, ok, why))

print("== 无 key 服务：必须 available=False 且零网络请求 ==")
router = SearchRouter()
reset_http_stats()
keyed = [p for p in router.providers if p.requires_credentials]
for p in keyed:
    print("  %-8s available=%s" % (p.name, p.available()))
req = SearchRequest(query="secret key test", max_results=3)
for p in keyed:
    hits = p.search(req)
    print("  %-8s search -> %d hits, err=%s" % (p.name, len(hits), p.last_error))
st = http_stats()
print("  出网请求数（应为 0）:", st["count"], st["urls"])

print("== fetch_page: gov.uk ==")
r = fetch_page("https://www.gov.uk/")
print("  ok=%s status=%s chars=%d title=%s" % (r["ok"], r["status"], r["chars"], r["title"][:60]))
print("  text head:", r["text"][:120].replace("\n", " "))
print("  error:", r["error"])

print("== fetch_page: 内网拦截 ==")
r2 = fetch_page("http://127.0.0.1:8077/api/v1/home")
print("  ok=%s error=%s" % (r2["ok"], r2["error"]))
