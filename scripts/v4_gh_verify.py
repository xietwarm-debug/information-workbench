import json
import subprocess
import urllib.request

API = "https://api.github.com"
r = subprocess.run(["git", "credential", "fill"], cwd=r"E:\Work\search\information-workbench",
                   input="protocol=https\nhost=github.com\n\n", capture_output=True,
                   text=True, encoding="utf-8")
kv = dict(l.split("=", 1) for l in r.stdout.splitlines() if "=" in l)
TOKEN = kv["password"]
USER = kv["username"]
HDR = {"Authorization": "Bearer %s" % TOKEN, "Accept": "application/vnd.github+json",
       "User-Agent": "iw-verify"}


def api(path):
    req = urllib.request.Request(API + path, headers=HDR)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode() or "{}")


st, info = api("/repos/%s/information-workbench" % USER)
print("repo:", info.get("full_name"), "| private:", info.get("private"),
      "| default:", info.get("default_branch"), "| size KB:", info.get("size"))
print("url:", info.get("html_url"))

st, commit = api("/repos/%s/information-workbench/commits/main" % USER)
print("head commit:", commit.get("sha", "")[:10], "|", (commit.get("commit", {})
                                                         .get("message", "") or "")[:60])

st, tree = api("/repos/%s/information-workbench/git/trees/main?recursive=1" % USER)
paths = [t["path"] for t in tree.get("tree", []) if t["type"] == "blob"]
sizes = {t["path"]: t.get("size", 0) for t in tree.get("tree", []) if t["type"] == "blob"}
print("remote files:", len(paths))

risky = [p for p in paths if p.endswith(".env") or "/.env" in p]
big = sorted(((sizes[p], p) for p in paths), reverse=True)[:5]
dbs = [p for p in paths if p.endswith(".db") or p.endswith(".zip")]
print("risky(.env):", risky)
print("db/zip files:", dbs[:5], "共", len(dbs))
print("largest 5:")
for s, p in big:
    print("  %7.2f MB  %s" % (s / 1048576, p))
print("top-level:", sorted({p.split("/")[0] for p in paths}))
