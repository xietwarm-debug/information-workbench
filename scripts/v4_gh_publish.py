import json
import subprocess
import urllib.error
import urllib.request

ROOT = r"E:\Work\search\information-workbench"
r = subprocess.run(["git", "credential", "fill"], cwd=ROOT,
                   input="protocol=https\nhost=github.com\n\n", capture_output=True,
                   text=True, encoding="utf-8")
kv = dict(l.split("=", 1) for l in r.stdout.splitlines() if "=" in l)
TOKEN, USER = kv["password"], kv["username"]
HDR = {"Authorization": "Bearer %s" % TOKEN, "Accept": "application/vnd.github+json",
       "User-Agent": "iw-publish"}


def api(path, method="GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request("https://api.github.com" + path, data=data,
                                 method=method, headers=HDR)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode() or "{}")


st, info = api("/repos/%s/information-workbench" % USER, "PATCH", {
    "private": False,
    "description": "个人全球信息工作台 v0.4.1：信息采集 / 分层 AI 分析 / 事件聚类与档案 / "
                   "有界主动研究 / 证据分级与事实主张",
    "homepage": "",
})
print("set public:", st, "| private =", info.get("private"),
      "| visibility =", info.get("visibility"))

st2, _ = api("/repos/%s/information-workbench/topics" % USER, "PUT",
             {"names": ["information-retrieval", "osint", "fastapi", "react", "sqlite",
                        "ai-agents", "event-clustering", "research-automation",
                        "chinese", "knowledge-management"]})
print("topics:", st2)

st3, repo = api("/repos/%s/information-workbench" % USER)
print("final:", {"private": repo.get("private"), "visibility": repo.get("visibility"),
                 "default_branch": repo.get("default_branch"),
                 "html_url": repo.get("html_url"),
                 "size_kb": repo.get("size"), "topics": repo.get("topics")})

# 校验 README 是否可在匿名状态读取（公开后应可访问 raw）
raw = "https://raw.githubusercontent.com/%s/information-workbench/main/README.md" % USER
try:
    with urllib.request.urlopen(raw, timeout=30) as resp:
        text = resp.read().decode("utf-8")
    print("README 匿名可读:", resp.status, "| 字符数:", len(text))
    first = [l for l in text.splitlines() if l.strip()][:2]
    print("标题行:", first)
except Exception as e:  # noqa: BLE001
    print("README 匿名读取失败:", str(e)[:200])
