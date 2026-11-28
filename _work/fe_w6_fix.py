import io

API = r"E:\Work\search\information-workbench\frontend\src\api.ts"
RES = r"E:\Work\search\information-workbench\frontend\src\pages\Research.tsx"


def rd(p):
    return io.open(p, encoding="utf-8").read()


def wr(p, s):
    io.open(p, "w", encoding="utf-8", newline="\n").write(s)


# 1) api.ts：把误加到对象外的 v0.4 方法移进 export const api 对象里
s = rd(API)
marker = "  // ---- v0.4 主动研究\n"
i = s.find(marker)
assert i > 0, "marker not found"
block = s[i:].rstrip("\n")
head = s[:i].rstrip("\n")
assert head.endswith("};"), head[-40:]
head = head[:-2].rstrip("\n")
assert head.endswith('stats: () => req<any>("/stats"),'), head[-60:]
new = head + "\n" + block + "\n};\n"
wr(API, new)
print("api.ts rebuilt; lines:", new.count(chr(10)))
print("researchProviders before closing:", new.rstrip().endswith("};"))
print("stats kept:", 'stats: () => req<any>("/stats"),' in new)

# 2) Research.tsx：JSX 文本里的直引号改成中文引号
s = rd(RES)
old = '任务不会自动产生"结论"：只有真正抓到新材料才会记为新增证据。'
assert s.count(old) == 1
s = s.replace(old, "任务不会自动产生「结论」：只有真正抓到新材料才会记为新增证据。")
wr(RES, s)
print("Research.tsx quote fixed:", "「结论」" in rd(RES))
