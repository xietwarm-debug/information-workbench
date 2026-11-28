import json
import subprocess
import urllib.request
from pathlib import Path

ROOT = Path(r"E:\Work\search\information-workbench")


def git(*a, env=None):
    r = subprocess.run(["git", *a], cwd=str(ROOT), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=env)
    return r.returncode, ((r.stdout or "") + (r.stderr or ""))


# 种子数据恢复跟踪（这是项目初始信源库，不是隐私数据，6.6MB 可接受）
git("add", "-f", "data/imports/source_registry.json")
rc, out = git("-c", "user.email=iw@local", "-c", "user.name=IW Dev", "commit", "-q",
              "-m", "chore: 保留 Phase 1 信源库种子数据")
print("commit rc=%s" % rc)
rc, out = git("status", "--porcelain")
print("dirty:", [x for x in out.splitlines() if x.strip()][:5])

# 取凭据
inp = "protocol=https\nhost=github.com\n\n"
r = subprocess.run(["git", "credential", "fill"], input=inp, capture_output=True,
                   text=True, encoding="utf-8")
kv = dict(line.split("=", 1) for line in (r.stdout or "").splitlines() if "=" in line)
user, token = kv.get("username"), kv.get("password")
print("user:", user, "| token len:", len(token or ""))
if not token:
    raise SystemExit("没有可用凭据")

API = "https://api.github.com"
HDR = {"Authorization": "Bearer %s" % token, "Accept": "application/vnd.github+json",
       "User-Agent": "iw-v041-setup", "X-GitHub-Api-Version": "2022-11-28"}


def api(path, method="GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method, headers=HDR)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8") or "{}")


st, me = api("/user")
print("auth:", st, me.get("login") if isinstance(me, dict) else me)

REPO = "information-workbench"
st, info = api("/repos/%s/%s" % (user, REPO))
if st == 200:
    print("repo 已存在:", info.get("html_url"))
else:
    st, info = api("/user/repos", "POST", {
        "name": REPO,
        "description": "Information Workbench v0.4.1 —— 个人全球信息工作台："
                       "信息采集 / 分层 AI 分析 / 事件聚类与档案 / 有界主动研究",
        "private": True,
        "has_issues": True, "has_wiki": False, "auto_init": False,
    })
    print("create repo:", st, info.get("html_url") if st < 300 else info)
print("clone_url:", info.get("clone_url"))
print("ssh_url:", info.get("ssh_url"))
