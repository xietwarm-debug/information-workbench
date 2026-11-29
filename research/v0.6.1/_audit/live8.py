"""8 live HTTP checks for sampled new materials (task 2). Exactly 8 external GETs."""
import sys, json, re, unicodedata
sys.path.insert(0, r"E:\Work\search\information-workbench\backend")
sys.stdout.reconfigure(encoding='utf-8')
from urllib.parse import urlsplit
from app.registry import fetch, identity

sample = json.load(open(r"E:\Work\search\information-workbench\research\v0.6.1\_audit\sample.json",
                      encoding="utf-8"))
reg = {
 "src_4rwpphaokciwriid": ("Microsoft Research Blog", "https://www.microsoft.com/en-us/research/feed/", "Microsoft Research"),
 "src_bz6jjorth5qgnumq": ("美联储全部新闻稿", "https://www.federalreserve.gov/feeds/press_all.xml", "Federal Reserve Board"),
 "src_frwy2iqspql6gaow": ("PostgreSQL 官方发布与 RSS", "https://www.postgresql.org/versions.rss", "PostgreSQL Global Development Group"),
 "src_oqo4lhpvdoant6g7": ("Our World in Data", "https://ourworldindata.org/atom.xml", "Our World in Data"),
 "src_reg6lgdayyvcecgz": ("Carbon Brief", "https://www.carbonbrief.org/feed/", "Carbon Brief"),
 "src_s5znskllgcdyisjr": ("IETF Datatracker", "https://datatracker.ietf.org/api/v1/doc/document/", "Internet Engineering Task Force (IETF)"),
 "src_smasq3bajhqrji35": ("arXiv API (cat:cs.AI)", "https://export.arxiv.org/api/query?search_query=cat:cs.AI", "arXiv"),
 "src_ynmnhfs2ss2qfyo3": ("UK MHRA", "https://www.gov.uk/drug-safety-update.atom", "MHRA"),
 "src_zk6mtbgkivwdxi24": ("UK CMA Cases", "https://www.gov.uk/cma-cases.atom", "Competition and Markets Authority"),
}

def norm(s):
    s = unicodedata.normalize("NFKD", s or "")
    s = s.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    s = re.sub(r"[\u2013\u2014\-]", "-", s)
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()

# dedupe to exactly 8 distinct registry sources -> 8 requests
seen, picks = set(), []
for r in sample:
    if r["sid"] in seen:
        continue
    seen.add(r["sid"]); picks.append(r)
picks = picks[:8]
print("requests to issue:", len(picks))

client = fetch.HttpClient(min_interval=1.2, sleep=True, retries=1, total_deadline_s=30)
out = []
for r in picks:
    name, ep, pub = reg[r["sid"]]
    o = client.get(r["original_url"])
    body = (o.content or b"").decode("utf-8", "replace")
    txt = norm(body)
    # title match: allow whole-title and a distinctive fragment
    words = norm(r["original_title"]).split()
    frag = " ".join(words[:6]) if len(words) > 6 else " ".join(words)
    title_hit = bool(frag) and frag in txt
    # date check: yyyy-mm-dd variants
    d = (r["published_at"] or "")[:10]
    date_variants = {d, d.replace("-", "/")}
    if d:
        import datetime
        dt = datetime.date.fromisoformat(d)
        for fmt in ("%d %B %Y", "%B %d, %Y", "%d %b %Y", "%b %d, %Y", "%Y/%m/%d", "%d/%m/%Y"):
            date_variants.add(dt.strftime(fmt))
    date_hit = any(v.lower() in body.lower() for v in date_variants if v)
    art_host = identity.registrable_domain(identity.host_of(r["original_url"]))
    ep_host = identity.registrable_domain(identity.host_of(ep))
    host_ok = art_host == ep_host
    rec = dict(aid=r["article_id"], sid=r["sid"], source=name, url=r["original_url"],
               status=o.status, ok=o.ok, err=o.error_type, bytes=o.bytes_received,
               title=r["original_title"][:70], published=r["published_at"][:19],
               title_hit=title_hit, frag=frag[:50], date_hit=date_hit,
               art_host=art_host, ep_host=ep_host, host_ok=host_ok,
               lc=r["lc"], extraction=r["extraction_status"])
    out.append(rec)
    print(json.dumps(rec, ensure_ascii=False))
json.dump(out, open(r"E:\Work\search\information-workbench\research\v0.6.1\_audit\live8.json", "w",
                    encoding="utf-8"), ensure_ascii=False, indent=1)
print("\nSUMMARY: requests=%d ok=%d title_hit=%d date_hit=%d host_ok=%d"
      % (len(out), sum(1 for x in out if x["ok"]), sum(1 for x in out if x["title_hit"]),
         sum(1 for x in out if x["date_hit"]), sum(1 for x in out if x["host_ok"])))
