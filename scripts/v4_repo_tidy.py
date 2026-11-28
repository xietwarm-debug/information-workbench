import subprocess
from pathlib import Path

ROOT = Path(r"E:\Work\search\information-workbench")


def git(*a):
    r = subprocess.run(["git", *a], cwd=str(ROOT), capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return r.returncode, ((r.stdout or "") + (r.stderr or ""))


rc, out = git("ls-files", "-z")
files = [f for f in out.split("\0") if f]
print("total tracked:", len(files))

# 1) 清理文件名里带引号的垃圾路径（历史上 PowerShell 引号误入文件名）
bad = [f for f in files if f.startswith('"') or '"' in f]
print("带引号的路径:", bad[:5], "共", len(bad))
for f in bad:
    git("rm", "--cached", "-q", "--", f)

# 2) 大文件（> 5MB）也取消跟踪：数据库快照、导入大文件
big = []
for f in files:
    p = ROOT / f
    try:
        if p.is_file() and p.stat().st_size > 5 * 1024 * 1024:
            big.append((f, p.stat().st_size / 1048576))
    except OSError:
        pass
print(">5MB 已跟踪文件:")
for f, mb in big:
    print("  %6.1f MB  %s" % (mb, f))
    git("rm", "--cached", "-q", "--", f)

rc, out = git("-c", "user.email=iw@local", "-c", "user.name=IW Dev", "commit", "-q",
              "-m", "chore: 移除误入的引号路径与大体积数据文件（保留在发布 zip 中）")
print("commit rc=%s" % rc)

rc, out = git("ls-files")
print("now tracked:", len([x for x in out.splitlines() if x.strip()]))
rc, out = git("status", "--porcelain")
print("dirty entries:", len([x for x in out.splitlines() if x.strip()]))
