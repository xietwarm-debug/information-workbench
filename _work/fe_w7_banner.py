import io
import shutil

RES = r"E:\Work\search\information-workbench\frontend\src\pages\ResearchTask.tsx"
SHOT = r"E:\Work\search\information-workbench\evidence\v0.4\screenshots"

# 1) 保留「空态」首页截图（创建任务之前的状态）
shutil.copyfile(SHOT + r"\10_research_home.png",
                SHOT + r"\10_research_home_empty_state.png")
print("copied empty-state screenshot")

# 2) 未执行过的任务：横幅里补一句说明，避免把"没跑"误读成"跑了没找到"
s = io.open(RES, encoding="utf-8").read()
old = """          <div className="text-3xs text-amber-700 dark:text-amber-400 mt-0.5 leading-relaxed">
            effective_new_info = false：本次执行没有新增文章，也没有记录到新的证据发现。
            下面的查询记录与计划只说明「搜过什么」，不代表已经核实了任何主张。
          </div>
"""
new = """          <div className="text-3xs text-amber-700 dark:text-amber-400 mt-0.5 leading-relaxed">
            effective_new_info = false：本次执行没有新增文章，也没有记录到新的证据发现。
            下面的查询记录与计划只说明「搜过什么」，不代表已经核实了任何主张。
          </div>
          {t.current_iteration === 0 && (
            <div className="text-3xs text-amber-700 dark:text-amber-400 mt-0.5">
              注意：该任务还没有执行过任何一轮（轮次 0/{" "}{t.max_iterations}）。
              先点右侧「执行一轮」再判断是否有新证据。
            </div>
          )}
"""
assert s.count(old) == 1, "banner anchor not found"
s = s.replace(old, new, 1)
io.open(RES, "w", encoding="utf-8", newline="\n").write(s)
print("banner refined:", "还没有执行过任何一轮" in io.open(RES, encoding="utf-8").read())
