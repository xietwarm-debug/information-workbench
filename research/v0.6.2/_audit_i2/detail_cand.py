import json
import urllib.request

API = "http://127.0.0.1:8099/api/v1"
aid = 1386
with urllib.request.urlopen(API + "/articles/%d" % aid, timeout=120) as r:
    d = json.loads(r.read().decode("utf-8"))
keys = ["article_id", "title_zh", "original_title", "url", "canonical_url", "published_at",
        "value_tier", "domain", "source_tier", "content_kind", "extraction_status",
        "content_completeness", "content_grade", "registry_source_id", "source_metadata",
        "publisher_domain", "discovery_method", "time_state"]
out = {k: d.get(k) for k in keys}
out["clean_len"] = len((d.get("clean_content") or "").strip())
out["clean_head"] = (d.get("clean_content") or "")[:400]
out["summary"] = (d.get("summary_zh") or "")[:300]
print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
