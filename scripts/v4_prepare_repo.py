import subprocess
from pathlib import Path

ROOT = Path(r"E:\Work\search\information-workbench")


def git(*args: str) -> tuple[int, str]:
    r = subprocess.run(["git", *args], cwd=str(ROOT), capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return r.returncode, (r.stdout or "") + (r.stderr or "")


# 1) 让 git 不再跟踪临时/本地目录
rc, out = git("rm", "-r", "--cached", "-q", "_work")
print("untrack _work rc=%s" % rc)

# 2) 补 .gitignore
gi = ROOT / ".gitignore"
s = gi.read_text(encoding="utf-8") if gi.exists() else ""
need = ["_work/", "backups/", ".pytest_cache/", "**/__pycache__/", "*.log",
        "data/runtime/*.db", "data/runtime/*.db-*", "evidence/**/eval*_*.db",
        "evidence/**/db_snapshot*.db", "node_modules/", "dist/", ".env",
        "events/", "*.zip"]
added = []
for line in need:
    if line not in s.splitlines():
        s = s.rstrip("\n") + "\n" + line + "\n"
        added.append(line)
if added:
    gi.write_text(s if s.endswith("\n") else s + "\n", encoding="utf-8")
print("gitignore 追加:", added)

# 3) 若已被跟踪的 db/zip 也取消跟踪
for pat in ("*.zip",):
    rc, out = git("ls-files", pat)
    for f in (out or "").splitlines():
        if f.strip():
            git("rm", "--cached", "-q", f.strip())
            print("untrack:", f.strip())

rc, out = git("add", "-A")
print("add rc=%s" % rc)
rc, out = git("-c", "user.email=iw@local", "-c", "user.name=IW Dev", "commit", "-q",
              "-m", "chore: 发布前清理（不再跟踪 _work 临时目录与本地数据库）")
print("commit rc=%s %s" % (rc, out.strip()[:200]))

rc, out = git("ls-files")
files = [f for f in out.splitlines() if f.strip()]
print("tracked files:", len(files))
top = {}
for f in files:
    k = f.split("/")[0] if "/" in f else "(root)"
    top[k] = top.get(k, 0) + 1
print("by dir:", dict(sorted(top.items(), key=lambda x: -x[1])))
