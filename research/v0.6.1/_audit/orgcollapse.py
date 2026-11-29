import sqlite3, sys
sys.stdout.reconfigure(encoding='utf-8')
c = sqlite3.connect('file:data/runtime/workbench.db?mode=ro', uri=True)
c.row_factory = sqlite3.Row
def q(s, *a): return [dict(r) for r in c.execute(s, a)]
PLAT = {'github.com','github.io','gitlab.com','zenodo.org','figshare.com','arxiv.org','osf.io',
        'huggingface.co','openreview.net','medium.com','blogspot.com','substack.com','youtube.com',
        'x.com','twitter.com','linkedin.com','ec.europa.eu','europa.eu','gov.uk','gov.cn','gov.br',
        'go.jp','gov.au','gc.ca','gov.in','gov.sg','gov.hk','nasa.gov','who.int','worldbank.org',
        'un.org','wikipedia.org'}
orgs = q("select organization_id, display_name, canonical_domain from organizations")
print("orgs total", len(orgs))
plat = [o for o in orgs if (o['canonical_domain'] or '') in PLAT]
print("orgs keyed on a PLATFORM domain:", len(plat))
merged = 0
tot_src = 0
for o in plat:
    subs = q("""select publisher_name, count(*) n from registry_sources
                where organization_id=? and coalesce(publisher_role,role,'primary')='primary'
                group by 1""", o['organization_id'])
    n = len(subs)
    merged += max(0, n - 1)
    tot_src += sum(s['n'] for s in subs)
    print("  %-22s %-16s publishers=%d sources=%d %s"
          % (o['organization_id'], o['canonical_domain'], n, sum(s['n'] for s in subs),
             [s['publisher_name'] for s in subs]))
print()
print("extra distinct organizations hidden by platform-domain org keys:", merged)
print("sources involved:", tot_src)
print("=> if platform domains were excluded from org keys, primary_only_orgs would rise from",
      229, "to about", 229 + merged)
