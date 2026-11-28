import io

APP = r"E:\Work\search\information-workbench\frontend\src\App.tsx"
EV = r"E:\Work\search\information-workbench\frontend\src\pages\EventDetail.tsx"


def rd(p):
    return io.open(p, encoding="utf-8").read()


def wr(p, s):
    io.open(p, "w", encoding="utf-8", newline="\n").write(s)


def sub1(path, old, new, label):
    s = rd(path)
    n = s.count(old)
    if n != 1:
        raise SystemExit("FAIL %s: anchor count=%d" % (label, n))
    wr(path, s.replace(old, new, 1))
    print("OK", label)


# ---------------------------------------------------------------- App.tsx
sub1(APP,
     'import EventDetail from "./pages/EventDetail";\n',
     'import EventDetail from "./pages/EventDetail";\n'
     'import Research from "./pages/Research";\n'
     'import ResearchTask from "./pages/ResearchTask";\n'
     'import SourceCandidates from "./pages/SourceCandidates";\n',
     "App imports")

sub1(APP,
     '  { to: "/events", label: "事件中心", icon: "◈" },\n',
     '  { to: "/events", label: "事件中心", icon: "◈" },\n'
     '  { to: "/research", label: "主动研究", icon: "◐" },\n',
     "App nav")

sub1(APP,
     '            <Route path="/events/:id" element={<EventDetail />} />\n',
     '            <Route path="/events/:id" element={<EventDetail />} />\n'
     '            <Route path="/research" element={<Research />} />\n'
     '            <Route path="/research/task/:id" element={<ResearchTask />} />\n'
     '            <Route path="/sources/candidates" element={<SourceCandidates />} />\n',
     "App routes")

# ---------------------------------------------------------------- EventDetail.tsx
sub1(EV,
     'import { EventDetail as EvDetail, EventMeta } from "../types";\n',
     'import {\n'
     '  EventDetail as EvDetail, EventMeta, EventOtherClaim, ResearchGap,\n'
     '  RESEARCH_GAP_STATUS_LABEL, RESEARCH_GAP_TYPE_LABEL, RESEARCH_MODE_LABEL,\n'
     '} from "../types";\n',
     "EventDetail imports")

sub1(EV,
     'const SECTIONS = [\n',
     'const RESEARCH_ACTIONS: [string, string, string][] = [\n'
     '  ["查找原始来源", "PRIMARY_SOURCE", "STANDARD"],\n'
     '  ["补全缺失证据", "GAP_FILL", "STANDARD"],\n'
     '  ["搜索独立验证", "INDEPENDENT", "STANDARD"],\n'
     '  ["搜索最新进展", "FOLLOWUP", "QUICK"],\n'
     '  ["深入研究", "GAP_FILL", "DEEP"],\n'
     '];\n\n'
     'const SECTIONS = [\n',
     "EventDetail consts")

sub1(EV,
     '  const [selArticles, setSelArticles] = useState<number[]>([]);\n',
     '  const [selArticles, setSelArticles] = useState<number[]>([]);\n'
     '  // v0.4 主动研究\n'
     '  const [researchTask, setResearchTask] = useState<any>(null);\n'
     '  const [analyzed, setAnalyzed] = useState<any>(null);\n',
     "EventDetail state")

sub1(EV,
     '  const gaps = useQuery({ queryKey: ["event-gaps", id], queryFn: () => api.eventGaps(id), enabled: !!id });\n',
     '  const gaps = useQuery({ queryKey: ["event-gaps", id], queryFn: () => api.eventGaps(id), enabled: !!id });\n'
     '  // v0.4：事件的证据缺口（research_gaps 表）\n'
     '  const rgaps = useQuery({\n'
     '    queryKey: ["research-gaps", id],\n'
     '    queryFn: () => api.researchGaps({ event_id: id }),\n'
     '    enabled: !!id,\n'
     '  });\n',
     "EventDetail rgaps query")

sub1(EV,
     '  const d = ev.data;\n',
     '  const d = ev.data;\n'
     '  const otherClaims: EventOtherClaim[] =\n'
     '    ((d as unknown as { other_claims?: EventOtherClaim[] } | undefined)?.other_claims) || [];\n'
     '  const researchGapItems = (rgaps.data?.items || []) as ResearchGap[];\n'
     '  const openResearchGaps = researchGapItems.filter(\n'
     '    (g) => ["OPEN", "SEARCHING", "PARTIALLY_RESOLVED"].includes(g.status));\n',
     "EventDetail derived")

sub1(EV,
     '  const mExport = useMutation({ mutationFn: () => api.eventExportOne(id) });\n',
     '  const mExport = useMutation({ mutationFn: () => api.eventExportOne(id) });\n'
     '  // v0.4：建研究任务（run:false，不自动执行）与缺口分析\n'
     '  const mResearch = useMutation({\n'
     '    mutationFn: (p: { task_type: string; mode: string }) =>\n'
     '      api.createResearchTask({ task_type: p.task_type, mode: p.mode, event_id: id, run: false }),\n'
     '    onSuccess: (r) => {\n'
     '      setResearchTask(r);\n'
     '      qc.invalidateQueries({ queryKey: ["research-overview"] });\n'
     '      qc.invalidateQueries({ queryKey: ["research-gaps", id] });\n'
     '    },\n'
     '  });\n'
     '  const mAnalyzeGaps = useMutation({\n'
     '    mutationFn: () => api.analyzeEventGaps(id),\n'
     '    onSuccess: (r) => {\n'
     '      setAnalyzed(r);\n'
     '      qc.invalidateQueries({ queryKey: ["research-gaps", id] });\n'
     '      qc.invalidateQueries({ queryKey: ["research-overview"] });\n'
     '    },\n'
     '  });\n',
     "EventDetail mutations")

INTEGRITY = '''        <div className="card p-2" id="integrity">
          <div className="text-3xs text-ink-400 mb-1">证据完整性</div>
          <div className="grid grid-cols-2 gap-x-3">
            <Row k="现有材料" v={`${d.article_count} 篇`} />
            <Row k="独立原始材料" v={`${d.independent_source_count} 个`} />
            <Row k="已确认事实" v={`${d.facts.length} 条`} />
            <Row k="未核实主张" v={`${otherClaims.length} 条`} />
            <Row k="争议" v={`${d.disputes.length} 条`} />
            <Row k="未解决缺口" v={rgaps.isLoading ? "读取中…" : `${openResearchGaps.length} 个`} />
          </div>
          <div className="mt-1 text-3xs text-ink-400 leading-relaxed">
            独立原始材料按 source_identity 分组计数，不等于媒体数量；转载不计入。
          </div>
          {otherClaims.length > 0 && (
            <div className="mt-1 space-y-0.5">
              {otherClaims.slice(0, 3).map((c) => (
                <div key={c.claim_id} className="text-3xs text-ink-500 leading-snug">
                  · {c.text}
                  <span className="text-ink-400">
                    （{c.status_label || c.status}{c.claimant ? "｜" + c.claimant : ""}）
                  </span>
                </div>
              ))}
            </div>
          )}
          {openResearchGaps.length > 0 && (
            <div className="mt-1 space-y-0.5">
              {openResearchGaps.slice(0, 3).map((g) => (
                <div key={g.gap_id} className="text-3xs text-ink-500 leading-snug">
                  · {RESEARCH_GAP_TYPE_LABEL[g.gap_type] || g.gap_type}
                  <span className="text-ink-400">
                    （{RESEARCH_GAP_STATUS_LABEL[g.status] || g.status}）
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="card p-2" id="active-research">
          <div className="text-3xs text-ink-400 mb-1">主动研究（只建任务，不自动执行）</div>
          <div className="grid grid-cols-1 gap-1">
            {RESEARCH_ACTIONS.map(([label, taskType, m]) => (
              <button key={label} className="btn btn-ghost w-full !py-0.5 text-3xs"
                onClick={() => mResearch.mutate({ task_type: taskType, mode: m })}
                disabled={mResearch.isPending}>
                {label}（{RESEARCH_MODE_LABEL[m] || m}）
              </button>
            ))}
            <button className="btn btn-ghost w-full !py-0.5 text-3xs"
              onClick={() => mAnalyzeGaps.mutate()} disabled={mAnalyzeGaps.isPending}>
              {mAnalyzeGaps.isPending ? "分析中…" : "分析证据缺口"}
            </button>
          </div>
          {mResearch.error && (
            <div className="text-3xs text-red-600 dark:text-red-400 mt-1">
              创建任务失败：{(mResearch.error as Error).message}
            </div>
          )}
          {mAnalyzeGaps.error && (
            <div className="text-3xs text-red-600 dark:text-red-400 mt-1">
              分析失败：{(mAnalyzeGaps.error as Error).message}
            </div>
          )}
          {researchTask && (
            <div className="mt-1.5 rounded-md border border-accent/40 bg-accent-mute/50 dark:bg-accent/10 px-2 py-1">
              <div className="text-3xs text-ink-700 dark:text-ink-200">
                已创建任务 <span className="font-mono">{researchTask.task_id}</span>
                {researchTask.gaps_detected != null && <> · 识别缺口 {researchTask.gaps_detected} 个</>}
              </div>
              <button className="text-3xs text-accent underline decoration-dotted"
                onClick={() => nav(`/research/task/${researchTask.task_id}`)}>去任务页执行 →</button>
            </div>
          )}
          {analyzed && (
            <div className="mt-1.5">
              <div className="text-3xs text-ink-400">
                缺口分析：识别 {analyzed.detected ?? 0} · 新建 {analyzed.created ?? 0}
                · 更新 {analyzed.updated ?? 0}
              </div>
              {(analyzed.items || []).slice(0, 8).map((g: ResearchGap) => (
                <div key={g.gap_id} className="text-3xs py-0.5">
                  <span className={`chip text-3xs ${g.priority <= 1 ? "text-red-600 border-red-300"
                    : g.priority === 2 ? "text-amber-700 border-amber-400/50" : ""}`}>P{g.priority}</span>
                  <span className="ml-1 text-ink-600 dark:text-ink-300">
                    {RESEARCH_GAP_TYPE_LABEL[g.gap_type] || g.gap_type}
                  </span>
                  <div className="text-ink-400 leading-snug">{g.description}</div>
                </div>
              ))}
            </div>
          )}
        </div>

'''

sub1(EV,
     '        {gaps.data && (\n',
     INTEGRITY + '        {gaps.data && (\n',
     "EventDetail integrity card")

# 校验
s = rd(EV)
for probe in ["证据完整性", "主动研究（只建任务", "分析证据缺口", "查找原始来源", "mAnalyzeGaps"]:
    print("EV probe", probe, probe in s)
a = rd(APP)
for probe in ['"主动研究"', "/research/task/:id", "SourceCandidates", "◐"]:
    print("App probe", probe, probe in a)
print("EV lines:", s.count(chr(10)), "App lines:", a.count(chr(10)))
