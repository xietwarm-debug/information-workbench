# -*- coding: utf-8 -*-
"""第五轮：baidu 结构、360 跳转解析、gov.uk API 参数、marginalia 结构。"""
import re
import urllib.parse
import urllib.request
import json

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")


def get(url, timeout=20, headers=None):
    h = {"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(), r.geturl()
    except Exception as e:  # noqa
        return getattr(e, "code", 0) or 0, b"", str(e)


st, body, _ = get("https://www.baidu.com/s?wd=" + urllib.parse.quote("欧盟 人工智能法案 实施时间") + "&rn=10",
                  headers={"Cookie": "BAIDUID=x:FG=1"})
h = body.decode("utf-8", "replace")
print("baidu status=%s len=%d title=%s" % (st, len(h), re.search(r"<title>(.*?)</title>", h, re.S).group(1)[:60] if "<title>" in h else "?"))
print("  c-container=%d h3=%d mu=%d" % (h.count("c-container"), h.count("<h3"), h.count('data-landurl')))

# 360 跳转能否解析出真实地址
st, body, _ = get("https://www.so.com/s?q=" + urllib.parse.quote("欧盟 人工智能法案 实施时间"))
h = body.decode("utf-8", "replace")
m = re.search(r'<h3[^>]*>\s*<a[^>]+href="([^"]+)"', h, re.S)
if m:
    link = m.group(1)
    print("360 link:", link[:100])
    st2, body2, final = get(link)
    print("  resolve status=%s final=%s" % (st2, final[:110]))
    print("  real url in body:", re.findall(r'URL=[\'"]?([^"\'>]+)', body2.decode("utf-8", "replace")[:3000])[:2])

# gov.uk api 参数：日期范围 / 排序 / 更多字段
url = ("https://www.gov.uk/api/search.json?q=" + urllib.parse.quote("artificial intelligence")
       + "&count=3&fields=title,link,description,public_timestamp,content_store_document_type&order=-public_timestamp")
st, body, _ = get(url)
print("govuk api(ordered) status=%s" % st)
if st == 200:
    d = json.loads(body)
    for x in d.get("results", []):
        print("  -", x.get("public_timestamp", "")[:10], "|", x.get("content_store_document_type"), "|", x.get("title", "")[:50])

# marginalia 结构（是否仍有公开 HTML 结果）
st, body, final = get("https://search.marginalia.nu/search?query=AI+safety+institute")
h = body.decode("utf-8", "replace")
print("marginalia status=%s final=%s len=%d a-href=%d" % (st, final[:80], len(h), len(re.findall(r'<a[^>]+href="(https?://[^"]+)"', h))))
for u in re.findall(r'<a[^>]+href="(https?://[^"]+)"', h)[:6]:
    print("   ", u[:90])

# federalregister 带日期过滤
st, body, _ = get("https://www.federalregister.gov/api/v1/documents.json?conditions[term]=artificial+intelligence"
                  "&conditions[publication_date][gte]=2025-01-01&per_page=3"
                  "&fields[]=title&fields[]=html_url&fields[]=publication_date")
print("fedreg status=%s" % st)
if st == 200:
    d = json.loads(body)
    print("  count=%s" % d.get("count"))
    for x in d.get("results", []):
        print("  -", x.get("publication_date"), "|", x.get("title", "")[:60])
