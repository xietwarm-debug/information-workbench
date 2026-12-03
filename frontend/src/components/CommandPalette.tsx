/**
 * frontend/src/components/CommandPalette.tsx
 *
 * Information Workbench v0.5 — 全局键盘命令面板（`Ctrl+K` / `⌘K`）
 *
 * 核心能力：
 * 1. 全站 14 条核心路由瞬时跳转（支持中文名、拼音首字母缩写与英文别名检索，如 `signals` / `rxh` -> 弱信号探索）。
 * 2. 快速全文检索跳转：输入任意关键词即可一键跳往 `/stream?q=...`（可通过 `searchPath` 自定义）。
 * 3. 实体 ID 直达：输入 `EV...` 直达事件档案 `/events/:id`，输入 `RT...` 直达研究任务 `/research/task/:id`，
 *    输入 `#123` 直达单篇原文 `/article/123`。
 * 4. 一键发起「自由研究提问」（Launch Free Research Question）：无需离开当前阅读上下文，
 *    选定研究深度（快速核查 / 标准深挖 / 深度溯源）后直接创建并启动有界研究任务，随后跳转任务页追踪。
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { api } from "../api";
import { RESEARCH_MODE_META, SemanticTone, TONE_STYLES } from "../lib/labels";
import { TABULAR_NUM_CLASS } from "../lib/format";

export interface CommandRouteItem {
  id: string;
  to: string;
  label: string;
  group: "核心情报流" | "研究与验证" | "信源与知识库" | "工程与治理";
  subtitle: string;
  keywords: string[];
  shortcutHint?: string;
  tone?: SemanticTone;
}

/**
 * 全站 14 条标准路由清单（覆盖晨间分诊、事件中心、弱信号实验、主动研究、信息流、信源治理与知识沉淀）
 */
export const COMMAND_ROUTES: readonly CommandRouteItem[] = [
  {
    id: "route-today-intel",
    to: "/",
    label: "今日简报",
    group: "核心情报流",
    subtitle: "查看当天发生了什么，也可以生成一份事件简报。",
    keywords: ["今日情报", "today", "intel", "home", "jrqb", "shouye", "晨间", "分诊", "首页"],
    shortcutHint: "G T",
    tone: "emerald",
  },
  {
    id: "route-events",
    to: "/events",
    label: "看事件进展",
    group: "核心情报流",
    subtitle: "选一个事件，按时间查看进展和相关报道。",
    keywords: ["事件中心", "events", "dossier", "sjzx", "shijian", "聚类", "时间线", "档案"],
    shortcutHint: "G E",
    tone: "indigo",
  },
  {
    id: "route-signals",
    to: "/signals",
    label: "待核实的线索",
    group: "核心情报流",
    subtitle: "打开一条线索，看看哪些材料支持它，哪些材料提出了疑问。",
    keywords: ["弱信号与机会探索", "signals", "weak", "hypothesis", "opportunity", "rxh", "jihui", "趋势", "假设"],
    shortcutHint: "G W",
    tone: "amber",
  },
  {
    id: "route-stream",
    to: "/stream",
    label: "全局信息流与检索",
    group: "核心情报流",
    subtitle: "跨语种全文检索、多维质量过滤与对照阅读",
    keywords: ["stream", "search", "feed", "xxl", "jiansuo", "全文", "搜索"],
    shortcutHint: "G S",
    tone: "blue",
  },
  {
    id: "route-latest",
    to: "/latest",
    label: "找文章",
    group: "核心情报流",
    subtitle: "搜索已入库的文章，按日期、领域或材料类型筛选。",
    keywords: ["最新入库列表", "latest", "articles", "zxrk", "zuixin", "文章", "补采"],
  },
  {
    id: "route-brief-archive",
    to: "/home",
    label: "每日简报档案",
    group: "核心情报流",
    subtitle: "按日归档的结构化情报综述与导出记录",
    keywords: ["brief", "daily", "archive", "mrjb", "jianbao", "日报", "简报"],
  },
  {
    id: "route-research",
    to: "/research",
    label: "研究任务与报告",
    group: "研究与验证",
    subtitle: "查看研究任务和已有报告。运行需要 AI 的步骤前，可在设置中查看 AI 是否开启。",
    keywords: ["主动研究工作台", "research", "verify", "gap", "zdyj", "yanjiu", "缺口", "核实"],
    shortcutHint: "G R",
    tone: "violet",
  },
  {
    id: "route-watch",
    to: "/watch",
    label: "我关注的事件和专题",
    group: "研究与验证",
    subtitle: "查看已关注事件的进展，也可以按关键词追踪专题。",
    keywords: ["关注与持续盯防", "watch", "follow", "tracking", "gz", "dingfang", "追踪", "监控"],
    tone: "blue",
  },
  {
    id: "route-topics",
    to: "/topics",
    label: "专题与监测规则",
    group: "研究与验证",
    subtitle: "自定义主题词包、排除词与跨领域追踪策略",
    keywords: ["topics", "rules", "zt", "zhuanti", "关键词", "主题"],
  },
  {
    id: "route-sources",
    to: "/sources",
    label: "来源目录",
    group: "信源与知识库",
    subtitle: "按机构查找文章来源。目录数量包括尚未开通采集的机构。",
    keywords: ["权威信源库", "sources", "publishers", "channels", "xyk", "xinyuan", "机构", "订阅"],
  },
  {
    id: "route-source-candidates",
    to: "/sources/candidates",
    label: "候选信源审阅接入",
    group: "信源与知识库",
    subtitle: "研究过程中新发现信源的连通性探测与批准入库",
    keywords: ["candidates", "onboarding", "discover", "hxxy", "候选", "接入"],
    tone: "emerald",
  },
  {
    id: "route-notes",
    to: "/notes",
    label: "我的收藏和笔记",
    group: "信源与知识库",
    subtitle: "找回收藏的文章，查看和编辑阅读笔记。",
    keywords: ["收藏与研究笔记", "notes", "bookmarks", "obsidian", "export", "bj", "biji", "收藏", "导出"],
  },
  {
    id: "route-collect",
    to: "/collect",
    label: "采集文章",
    group: "工程与治理",
    subtitle: "手动检查已到期的订阅，每次最多 12 个。只有已获准且能对应到登记来源的订阅才会抓取文章。",
    keywords: ["采集与分析调度", "collect", "pipeline", "jobs", "queue", "cj", "diaodu", "采集", "队列"],
  },
  {
    id: "route-settings",
    to: "/settings",
    label: "设置与备份",
    group: "工程与治理",
    subtitle: "查看 AI 开关和预算，调整阅读设置或备份数据库。",
    keywords: ["系统与预算设置", "settings", "budget", "backup", "config", "sz", "shezhi", "设置", "预算"],
  },
] as const;

type PaletteActionItem = {
  id: string;
  kind: "search" | "research" | "entity" | "route";
  group: string;
  title: string;
  subtitle: string;
  badge?: string;
  tone?: SemanticTone;
  onSelect: () => void;
};

export interface CommandPaletteProps {
  /** 受控打开状态（若不传则内部自管理并自动监听全局 `Ctrl+K` / `⌘K`） */
  open?: boolean;
  onOpenChange?: (next: boolean) => void;
  /** 快速全文检索目标路径，默认 `/stream`（自动附带 `?q=...`） */
  searchPath?: string;
  /** 可选覆盖路由表 */
  routes?: readonly CommandRouteItem[];
}

const RESEARCH_MODES = ["QUICK", "STANDARD", "DEEP"] as const;
type QuickResearchMode = (typeof RESEARCH_MODES)[number];

export function CommandPalette({
  open: controlledOpen,
  onOpenChange,
  searchPath = "/stream",
  routes = COMMAND_ROUTES,
}: CommandPaletteProps) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const [uncontrolledOpen, setUncontrolledOpen] = useState(false);
  const isOpen = controlledOpen ?? uncontrolledOpen;

  const setOpen = useCallback(
    (next: boolean) => {
      if (controlledOpen === undefined) {
        setUncontrolledOpen(next);
      }
      onOpenChange?.(next);
    },
    [controlledOpen, onOpenChange],
  );

  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const [composerMode, setComposerMode] = useState(false);
  const [researchMode, setResearchMode] = useState<QuickResearchMode>("STANDARD");
  const [runImmediately, setRunImmediately] = useState(true);
  const inputRef = useRef<HTMLInputElement | null>(null);

  // 全局监听 Ctrl+K / Cmd+K
  useEffect(() => {
    const handleGlobalKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setOpen(!isOpen);
      } else if (e.key === "Escape" && isOpen) {
        e.preventDefault();
        if (composerMode) {
          setComposerMode(false);
        } else {
          setOpen(false);
        }
      }
    };
    window.addEventListener("keydown", handleGlobalKey);
    return () => window.removeEventListener("keydown", handleGlobalKey);
  }, [isOpen, composerMode, setOpen]);

  // 每次打开时重置焦点
  useEffect(() => {
    if (isOpen) {
      setActiveIndex(0);
      const timer = window.setTimeout(() => inputRef.current?.focus(), 15);
      return () => window.clearTimeout(timer);
    } else {
      setQuery("");
      setComposerMode(false);
    }
  }, [isOpen]);

  const launchResearchMutation = useMutation({
    mutationFn: async (params: { question: string; mode: QuickResearchMode; runNow: boolean }) => {
      const created = await api.createResearchTask({
        task_type: "MANUAL",
        mode: params.mode,
        question: params.question,
        run: false,
      });
      const taskId: string | undefined = created?.task_id ?? created?.task?.task_id;
      if (params.runNow && taskId) {
        // 触发首轮检索（不阻塞页面跳转，若立即返回则刷新缓存）
        void api.runResearchTask(taskId, 1, true).catch(() => undefined);
      }
      return { taskId, created };
    },
    onSuccess: ({ taskId }) => {
      void queryClient.invalidateQueries({ queryKey: ["research-overview"] });
      setOpen(false);
      if (taskId) {
        navigate(`/research/task/${encodeURIComponent(taskId)}`);
      } else {
        navigate("/research");
      }
    },
  });

  const trimmedQuery = query.trim();

  const items = useMemo<PaletteActionItem[]>(() => {
    const list: PaletteActionItem[] = [];
    const qLower = trimmedQuery.toLowerCase();

    // 1. 当输入包含内容时，优先提供「全文检索跳转」与「一键自由研究提问」及「ID 直达」
    if (trimmedQuery.length > 0) {
      // 识别事件 ID（EV...）、研究任务 ID（RT...）、文章 ID（#123）
      if (/^ev[a-z0-9_-]{4,}$/i.test(trimmedQuery)) {
        list.push({
          id: "jump-event-id",
          kind: "entity",
          group: "精准直达",
          title: `打开事件档案 ${trimmedQuery}`,
          subtitle: `直接跳转 /events/${trimmedQuery}`,
          badge: "事件 ID",
          tone: "indigo",
          onSelect: () => {
            setOpen(false);
            navigate(`/events/${encodeURIComponent(trimmedQuery)}`);
          },
        });
      }
      if (/^rt[a-z0-9_-]{4,}$/i.test(trimmedQuery)) {
        list.push({
          id: "jump-task-id",
          kind: "entity",
          group: "精准直达",
          title: `打开研究任务 ${trimmedQuery}`,
          subtitle: `直接跳转 /research/task/${trimmedQuery}`,
          badge: "任务 ID",
          tone: "violet",
          onSelect: () => {
            setOpen(false);
            navigate(`/research/task/${encodeURIComponent(trimmedQuery)}`);
          },
        });
      }
      const artMatch = trimmedQuery.match(/^#?(\d{1,9})$/);
      if (artMatch) {
        const aid = artMatch[1];
        list.push({
          id: "jump-article-id",
          kind: "entity",
          group: "精准直达",
          title: `查看原始文章 #${aid}`,
          subtitle: `直接打开原文详情 /article/${aid}`,
          badge: "文章 ID",
          tone: "emerald",
          onSelect: () => {
            setOpen(false);
            navigate(`/article/${aid}`);
          },
        });
      }

      list.push({
        id: "quick-search-stream",
        kind: "search",
        group: "即时检索与主动求证",
        title: `全文检索「${trimmedQuery}」`,
        subtitle: `跳往全局信息流检索标题、正文与机构（${searchPath}?q=${trimmedQuery}）`,
        badge: "全文检索",
        tone: "blue",
        onSelect: () => {
          setOpen(false);
          navigate(`${searchPath}?q=${encodeURIComponent(trimmedQuery)}`);
        },
      });

      list.push({
        id: "quick-launch-research-question",
        kind: "research",
        group: "即时检索与主动求证",
        title: `发起自由研究提问：「${trimmedQuery}」`,
        subtitle: "配置检索深度并创建有界主动研究任务，追溯一手证据与反例",
        badge: "主动研究",
        tone: "violet",
        onSelect: () => {
          setComposerMode(true);
        },
      });
    } else {
      // 无输入时置顶「发起自由研究提问」快捷入口
      list.push({
        id: "open-research-composer",
        kind: "research",
        group: "快捷行动",
        title: "发起自由研究提问…",
        subtitle: "输入任意待求证问题，自动生成有界检索计划并核验一手证据",
        badge: "一键立项",
        tone: "violet",
        onSelect: () => {
          setComposerMode(true);
          window.setTimeout(() => inputRef.current?.focus(), 10);
        },
      });
    }

    // 2. 过滤 14 条工作台路由
    const matchedRoutes = routes.filter((r) => {
      if (!qLower) return true;
      const haystack = [r.label, r.subtitle, r.to, r.group, ...r.keywords]
        .join(" ")
        .toLowerCase();
      return haystack.includes(qLower);
    });

    for (const r of matchedRoutes) {
      list.push({
        id: r.id,
        kind: "route",
        group: r.group,
        title: r.label,
        subtitle: r.subtitle,
        badge: r.to,
        tone: r.tone,
        onSelect: () => {
          setOpen(false);
          navigate(r.to);
        },
      });
    }

    return list;
  }, [trimmedQuery, routes, navigate, searchPath, setOpen]);

  useEffect(() => {
    setActiveIndex(0);
  }, [trimmedQuery, composerMode]);

  const handleInputKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (composerMode) {
      if (e.key === "Enter" && trimmedQuery.length > 0 && !launchResearchMutation.isPending) {
        e.preventDefault();
        launchResearchMutation.mutate({
          question: trimmedQuery,
          mode: researchMode,
          runNow: runImmediately,
        });
      }
      return;
    }

    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActiveIndex((prev) => (items.length > 0 ? (prev + 1) % items.length : 0));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActiveIndex((prev) =>
        items.length > 0 ? (prev - 1 + items.length) % items.length : 0,
      );
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (e.shiftKey && trimmedQuery.length > 0) {
        setComposerMode(true);
        return;
      }
      const target = items[activeIndex];
      target?.onSelect();
    }
  };

  if (!isOpen) return null;

  // 按分组聚合渲染，同时保持全局索引精确对齐键盘上下键
  const groupedSections: { group: string; entries: { item: PaletteActionItem; idx: number }[] }[] = [];
  items.forEach((item, idx) => {
    const existing = groupedSections.find((g) => g.group === item.group);
    if (existing) {
      existing.entries.push({ item, idx });
    } else {
      groupedSections.push({ group: item.group, entries: [{ item, idx }] });
    }
  });

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center px-4 pt-[11vh]"
      role="dialog"
      aria-modal="true"
      aria-label="全局命令与快速研究面板"
    >
      <div
        className="fixed inset-0 bg-slate-950/55 backdrop-blur-[2px]"
        onClick={() => setOpen(false)}
      />

      <div className="relative z-10 w-full max-w-xl overflow-hidden rounded-xl border border-slate-200 bg-white shadow-2xl dark:border-slate-800 dark:bg-slate-900">
        {/* 顶部搜索/提问输入栏 */}
        <div className="flex items-center gap-2.5 border-b border-slate-200/90 px-3.5 py-2.5 dark:border-slate-800">
          <svg
            className="h-4 w-4 shrink-0 text-slate-400 dark:text-slate-500"
            viewBox="0 0 16 16"
            fill="none"
            aria-hidden="true"
          >
            <circle cx="7" cy="7" r="4.6" stroke="currentColor" strokeWidth="1.5" />
            <path d="M10.6 10.6L14 14" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
          </svg>

          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={handleInputKeyDown}
            placeholder={
              composerMode
                ? "输入待核实的研究问题（例如：欧盟电池护照明细法规何时强制生效？）"
                : "跳转 14 个工作台视图、全文检索关键词、输入 EV/RT/#ID 或直接提问…"
            }
            className="min-w-0 flex-1 bg-transparent text-[13px] text-slate-900 placeholder:text-slate-400 focus:outline-none dark:text-slate-50 dark:placeholder:text-slate-500"
          />

          {composerMode && (
            <button
              type="button"
              onClick={() => setComposerMode(false)}
              className="rounded px-1.5 py-0.5 text-[11px] text-slate-500 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-800"
            >
              返回导航
            </button>
          )}
          <kbd className="kbd">Esc</kbd>
        </div>

        {/* 模式 A：一键发起自由研究提问面板 */}
        {composerMode ? (
          <div className="space-y-3 p-4">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-slate-800 dark:text-slate-100">
                配置有界自由研究任务（MANUAL）
              </span>
              <span className="text-[11px] text-violet-700 dark:text-violet-300">
                自动记录预算台账与 17 步证据溯源
              </span>
            </div>

            <div className="grid grid-cols-3 gap-2">
              {RESEARCH_MODES.map((m) => {
                const meta = RESEARCH_MODE_META[m];
                const selected = researchMode === m;
                return (
                  <button
                    key={m}
                    type="button"
                    onClick={() => setResearchMode(m)}
                    className={clsx(
                      "rounded-lg border p-2.5 text-left transition-colors",
                      selected
                        ? "border-violet-500/50 bg-violet-500/10 dark:border-violet-400/50 dark:bg-violet-500/15"
                        : "border-slate-200 hover:bg-slate-50 dark:border-slate-800 dark:hover:bg-slate-800/60",
                    )}
                  >
                    <div className="text-xs font-semibold text-slate-900 dark:text-slate-100">
                      {meta.label}
                    </div>
                    <div className="mt-0.5 text-[11px] leading-snug text-slate-500 dark:text-slate-400">
                      {meta.desc}
                    </div>
                  </button>
                );
              })}
            </div>

            <label className="flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300 select-none cursor-pointer">
              <input
                type="checkbox"
                checked={runImmediately}
                onChange={(e) => setRunImmediately(e.target.checked)}
                className="rounded border-slate-300 text-emerald-600 focus:ring-emerald-500"
              />
              <span>创建后立即启动第 1 轮检索并跳转至研究任务详情页</span>
            </label>

            {launchResearchMutation.error && (
              <div className="rounded-md border border-rose-500/40 bg-rose-50 px-3 py-2 text-xs text-rose-800 dark:bg-rose-950/40 dark:text-rose-200">
                任务创建失败：{(launchResearchMutation.error as Error).message}
              </div>
            )}

            <div className="flex items-center justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setComposerMode(false)}
                className="btn"
              >
                取消
              </button>
              <button
                type="button"
                disabled={!trimmedQuery || launchResearchMutation.isPending}
                onClick={() =>
                  launchResearchMutation.mutate({
                    question: trimmedQuery,
                    mode: researchMode,
                    runNow: runImmediately,
                  })
                }
                className="btn btn-primary"
              >
                {launchResearchMutation.isPending
                  ? "正在创建研究任务…"
                  : "立即立项并追踪 →"}
              </button>
            </div>
          </div>
        ) : (
          /* 模式 B：14 路由导航 + 即时检索列表 */
          <div className="max-h-[62vh] overflow-y-auto p-2">
            {groupedSections.map((sec) => (
              <div key={sec.group} className="mb-2 last:mb-0">
                <div className="px-2.5 py-1 text-[10px] font-semibold uppercase tracking-wider text-slate-400 dark:text-slate-500">
                  {sec.group}
                </div>
                <div className="space-y-0.5">
                  {sec.entries.map(({ item, idx }) => {
                    const active = idx === activeIndex;
                    const tone = item.tone ?? "slate";
                    return (
                      <button
                        key={item.id}
                        type="button"
                        onMouseEnter={() => setActiveIndex(idx)}
                        onClick={item.onSelect}
                        className={clsx(
                          "flex w-full items-center justify-between gap-3 rounded-lg px-2.5 py-2 text-left transition-colors",
                          active
                            ? "bg-slate-100 text-slate-950 dark:bg-slate-800/90 dark:text-slate-50"
                            : "text-slate-700 hover:bg-slate-50 dark:text-slate-300 dark:hover:bg-slate-800/40",
                        )}
                      >
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-2">
                            {tone !== "slate" && (
                              <span
                                className={clsx(
                                  "h-1.5 w-1.5 shrink-0 rounded-full",
                                  TONE_STYLES[tone].dot,
                                )}
                              />
                            )}
                            <span className="truncate text-[13px] font-medium">
                              {item.title}
                            </span>
                          </div>
                          <div className="mt-0.5 truncate text-[11px] text-slate-500 dark:text-slate-400">
                            {item.subtitle}
                          </div>
                        </div>

                        {item.badge && (
                          <span
                            className={clsx(
                              "shrink-0 rounded border px-1.5 py-0.5 font-mono text-[10px]",
                              TABULAR_NUM_CLASS,
                              item.kind === "route"
                                ? "border-slate-200 bg-slate-50 text-slate-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-400"
                                : TONE_STYLES[tone].badge,
                            )}
                          >
                            {item.badge}
                          </span>
                        )}
                      </button>
                    );
                  })}
                </div>
              </div>
            ))}
          </div>
        )}

        {/* 底部快捷键说明栏 */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200/80 bg-slate-50/80 px-3.5 py-1.5 text-[11px] text-slate-500 dark:border-slate-800 dark:bg-slate-950/60 dark:text-slate-400">
          <div className="flex items-center gap-3">
            <span className="inline-flex items-center gap-1">
              <kbd className="kbd">↑</kbd>
              <kbd className="kbd">↓</kbd>
              <span>选择</span>
            </span>
            <span className="inline-flex items-center gap-1">
              <kbd className="kbd">Enter</kbd>
              <span>执行</span>
            </span>
            {!composerMode && (
              <span className="inline-flex items-center gap-1">
                <kbd className="kbd">Shift</kbd>+<kbd className="kbd">Enter</kbd>
                <span>直接研究提问</span>
              </span>
            )}
          </div>
          <span className={clsx("font-mono text-[10px] text-slate-400", TABULAR_NUM_CLASS)}>
            14 视图已就绪 · Ctrl+K
          </span>
        </div>
      </div>
    </div>
  );
}

/**
 * 顶栏可复用的命令面板触发按钮（显示搜索提示与 `Ctrl K` 快捷键徽标）
 */
export function CommandPaletteTrigger({
  onClick,
  className,
}: {
  onClick: () => void;
  className?: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={clsx(
        "inline-flex items-center justify-between gap-3 rounded-md border border-slate-200 bg-slate-50/80 px-2.5 py-1 text-xs text-slate-500 transition-colors hover:border-slate-300 hover:bg-white hover:text-slate-800 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-400 dark:hover:border-slate-700 dark:hover:text-slate-200",
        className,
      )}
    >
      <span className="whitespace-nowrap">全局跳转 · 检索 · 提问</span>
      <span className="inline-flex items-center gap-0.5 shrink-0">
        <kbd className="kbd">Ctrl</kbd>
        <kbd className="kbd">K</kbd>
      </span>
    </button>
  );
}
