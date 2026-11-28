import io

RES = r"E:\Work\search\information-workbench\frontend\src\pages\ResearchTask.tsx"

s = io.open(RES, encoding="utf-8").read()

old = """            下面的查询记录与计划只说明"搜过什么"，不代表已经核实了任何主张。
          </div>
        </div>
      )}
"""
new = """            下面的查询记录与计划只说明「搜过什么」，不代表已经核实了任何主张。
          </div>
          {t.current_iteration === 0 && (
            <div className="text-3xs text-amber-700 dark:text-amber-400 mt-0.5">
              注意：该任务还没有执行过任何一轮（轮次 0/{t.max_iterations}）。
              先点右侧「执行一轮」再判断是否有新证据。
            </div>
          )}
        </div>
      )}
"""
assert s.count(old) == 1, "anchor count=%d" % s.count(old)
s = s.replace(old, new, 1)
io.open(RES, "w", encoding="utf-8", newline="\n").write(s)

s2 = io.open(RES, encoding="utf-8").read()
print("refined:", "还没有执行过任何一轮" in s2, "| quotes:", "「搜过什么」" in s2)
print("straight quote left in banner:", '只说明"搜过什么"' in s2)
