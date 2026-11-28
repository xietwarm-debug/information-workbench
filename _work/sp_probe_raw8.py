# -*- coding: utf-8 -*-
"""查看 data.europa.eu 返回结构，便于 official_site 适配器解析。"""
import json
import urllib.request

u = "https://data.europa.eu/api/hub/search/search?q=AI%20Act&limit=2"
req = urllib.request.Request(u, headers={
    "User-Agent": "InformationWorkbench/0.4 (+local research)", "Accept": "application/json"})
d = json.load(urllib.request.urlopen(req, timeout=20))
rs = d["result"]["results"]
print("keys:", list(rs[0]))
print(json.dumps(rs[0], ensure_ascii=False)[:1500])
print("==", d["result"].get("count"))
