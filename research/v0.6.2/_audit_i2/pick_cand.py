import json
import urllib.request

API = "http://127.0.0.1:8099/api/v1"


def get(path):
    with urllib.request.urlopen(API + path, timeout=120) as r:
        return json.loads(r.read().decode("utf-8"))


items = get("/articles?size=200&sort=time&value_tier=S,A")["items"]
print("total", len(items))
cands = []
for c in items:
    if (c.get("extraction_status") or "") != "ok":
        continue
    cands.append({k: c.get(k) for k in ("article_id", "title_zh", "url", "published_at",
                                        "value_tier", "domain", "source_tier", "content_kind")})
print("ok candidates", len(cands))
for c in cands[:25]:
    print(c["article_id"], "|", c["value_tier"], "|", (c["published_at"] or "")[:10], "|",
          (c["url"] or "")[:70], "|", (c["title_zh"] or "")[:40])
json.dump(cands, open(r"E:\Work\search\iw-v062\research\v0.6.2\_audit_i2\evidence\cands.json",
                      "w", encoding="utf-8"), ensure_ascii=False, indent=1)
