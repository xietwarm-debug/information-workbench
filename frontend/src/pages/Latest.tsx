import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import ArticleList, { Density } from "../components/ArticleList";
import ArticleDetailPane from "../components/ArticleDetail";
import { Empty, ErrorBox, Loading } from "../components/ui";
import { QUALITY_TABS, QualityTab } from "../components/labels";
import { ArticleCard, Facet, Page } from "../types";

const SORTS = [
  { v: "time", label: "时间优先" },
  { v: "global", label: "全局重要性" },
  { v: "importance", label: "评分优先" },
  { v: "collected", label: "采集时间" },
];
const WINDOWS = [
  { v: "", label: "不限时间" },
  { v: "24", label: "24 小时" },
  { v: "72", label: "3 天" },
  { v: "168", label: "7 天" },
];
const VALUE_TIERS = [
  { v: "", label: "全部层级" },
  { v: "S,A", label: "S + A" },
  { v: "S", label: "仅 S" },
  { v: "A", label: "仅 A" },
  { v: "B", label: "仅 B" },
  { v: "C", label: "仅 C" },
  { v: "U", label: "仅 U（待判定）" },
];

const SAVED_KEY = "iw-filters-latest";
const DENSITY_KEY = "iw-density";

type Filters = {
  quality: string; value_tier: string; domain: string; region: string; country: string;
  tier: string; content_type: string; since_hours: string; sort: string; unread_only: boolean;
};

const FILTER_KEYS: (keyof Filters)[] = [
  "quality", "value_tier", "domain", "region", "country",
  "tier", "content_type", "since_hours", "sort", "unread_only",
];

function readFilters(sp: URLSearchParams): Filters {
  return {
    quality: sp.get("quality") ?? "all",
    value_tier: sp.get("value_tier") ?? "",
    domain: sp.get("domain") ?? "",
    region: sp.get("region") ?? "",
    country: sp.get("country") ?? "",
    tier: sp.get("tier") ?? "",
    content_type: sp.get("content_type") ?? "",
    since_hours: sp.get("since_hours") ?? "",
    sort: sp.get("sort") ?? "time",
    unread_only: sp.get("unread_only") === "1",
  };
}

/** 把状态写进 URL（可分享 / 可刷新保持），并去掉默认值保持 URL 干净 */
function filtersToParams(f: Filters, q: string, page: number): URLSearchParams {
  const next = new URLSearchParams();
  if (q) next.set("q", q);
  if (f.quality && f.quality !== "all") next.set("quality", f.quality);
  if (f.value_tier) next.set("value_tier", f.value_tier);
  if (f.domain) next.set("domain", f.domain);
  if (f.region) next.set("region", f.region);
  if (f.country) next.set("country", f.country);
  if (f.tier) next.set("tier", f.tier);
  if (f.content_type) next.set("content_type", f.content_type);
  if (f.since_hours) next.set("since_hours", f.since_hours);
  if (f.sort && f.sort !== "time") next.set("sort", f.sort);
  if (f.unread_only) next.set("unread_only", "1");
  if (page > 1) next.set("page", String(page));
  return next;
}

export default function Latest() {
  const qc = useQueryClient();
  const [sp, setSp] = useSearchParams();
  const [selected, setSelected] = useState<number | null>(null);
  const [page, setPage] = useState(() => Number(sp.get("page") ?? 1) || 1);
  const [filters, setFilters] = useState<Filters>(() => readFilters(sp));
  const [density, setDensity] = useState<Density>(
    () => ((localStorage.getItem(DENSITY_KEY) as Density) ?? "summary"));
  const [savedMsg, setSavedMsg] = useState<string | null>(null);
  const appliedSaved = useRef(false);
  const q = sp.get("q") ?? "";
  const facets = useQuery({ queryKey: ["facets"], queryFn: api.facets, staleTime: 300_000 });

  // 首次进入：URL 完全为空且有已保存筛选 → 自动套用
  useEffect(() => {
    if (appliedSaved.current) return;
    appliedSaved.current = true;
    if (sp.toString() !== "") return;
    try {
      const raw = localStorage.getItem(SAVED_KEY);
      if (!raw) return;
      const saved = JSON.parse(raw) as Partial<Filters> & { q?: string };
      const next = filtersToParams({ ...readFilters(new URLSearchParams()), ...saved }, saved.q ?? "", 1);
      if (next.toString()) {
        setFilters(readFilters(next));
        setSp(next, { replace: true });
        setSavedMsg("已套用上次保存的筛选");
      }
    } catch {
      /* 忽略损坏的本地存储 */
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    setPage(1);
  }, [filters, q]);

  const params = useMemo(() => ({
    page, size: 40, sort: filters.sort, q: q || undefined,
    quality: filters.quality && filters.quality !== "all" ? filters.quality : undefined,
    value_tier: filters.value_tier || undefined,
    domain: filters.domain || undefined,
    region: filters.region || undefined,
    country: filters.country || undefined,
    tier: filters.tier || undefined,
    content_type: filters.content_type || undefined,
    since_hours: filters.since_hours || undefined,
    unread_only: filters.unread_only || undefined,
  }), [page, filters, q]);

  const list = useQuery<Page<ArticleCard>>({
    queryKey: ["articles", params],
    queryFn: () => api.articles(params),
  });

  const starMut = useMutation({
    mutationFn: (p: { id: number; starred: boolean }) => api.setState(p.id, { starred: p.starred }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["articles"] });
      qc.invalidateQueries({ queryKey: ["collections"] });
    },
  });

  const commit = useCallback((next: Filters, nextQ = q, nextPage = 1) => {
    setFilters(next);
    setPage(nextPage);
    setSp(filtersToParams(next, nextQ, nextPage), { replace: true });
  }, [q, setSp]);

  const set = (k: keyof Filters, v: string | boolean) => {
    const next = { ...filters, [k]: v } as Filters;
    commit(next, q, 1);
  };

  const items = list.data?.items ?? [];

  // 键盘：j/k 上下选择，s 收藏
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" ||
        t.tagName === "SELECT" || t.isContentEditable)) return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const key = e.key.toLowerCase();
      if (key !== "j" && key !== "k" && key !== "s") return;
      if (!items.length) return;
      e.preventDefault();
      if (key === "s") {
        const cur = items.find((i) => i.article_id === selected);
        if (cur) starMut.mutate({ id: cur.article_id, starred: !cur.starred });
        return;
      }
      const idx = items.findIndex((i) => i.article_id === selected);
      let next = idx < 0 ? 0 : key === "j" ? idx + 1 : idx - 1;
      next = Math.max(0, Math.min(items.length - 1, next));
      const id = items[next].article_id;
      setSelected(id);
      requestAnimationFrame(() => {
        document.getElementById(`art-${id}`)?.scrollIntoView({ block: "nearest" });
      });
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [items, selected, starMut]);

  const saveFilters = () => {
    try {
      localStorage.setItem(SAVED_KEY, JSON.stringify({ ...filters, q }));
      setSavedMsg("已保存当前筛选（下次进入自动套用）");
    } catch {
      setSavedMsg("本地存储不可用");
    }
  };
  const applySaved = () => {
    try {
      const raw = localStorage.getItem(SAVED_KEY);
      if (!raw) { setSavedMsg("还没有保存过筛选"); return; }
      const saved = JSON.parse(raw) as Partial<Filters> & { q?: string };
      const next = { ...readFilters(new URLSearchParams()), ...saved } as Filters;
      commit(next, saved.q ?? "", 1);
      setSavedMsg("已套用保存的筛选");
    } catch {
      setSavedMsg("读取保存的筛选失败");
    }
  };
  const clearSaved = () => {
    localStorage.removeItem(SAVED_KEY);
    setSavedMsg("已清除保存的筛选");
  };
  const setDensityPersist = (v: Density) => {
    setDensity(v);
    try { localStorage.setItem(DENSITY_KEY, v); } catch { /* ignore */ }
  };

  const activeTab = (QUALITY_TABS.find((t) => t.v === filters.quality)?.v ?? "all") as QualityTab;

  return (
    <div className="flex h-full min-h-0">
      <div className="flex w-[440px] shrink-0 flex-col border-r border-ink-200 dark:border-ink-800">
        {/* ---- 快捷质量 tabs ---- */}
        <div className="border-b border-ink-100 dark:border-ink-800 px-2 py-1.5 space-y-1.5">
          <div className="flex items-center gap-1 overflow-x-auto">
            {QUALITY_TABS.map((t) => (
              <button key={t.v}
                className={`shrink-0 px-2 py-1 rounded text-2xs transition-colors ${activeTab === t.v
                  ? "bg-accent text-white" : "text-ink-500 hover:bg-ink-100 dark:hover:bg-ink-800"}`}
                onClick={() => set("quality", t.v)}
                title={`质量筛选 quality=${t.v}`}>
                {t.label}
              </button>
            ))}
            <span className="ml-auto shrink-0 text-3xs text-ink-400 font-mono">
              {list.data?.total ?? "—"} 条
            </span>
          </div>

          {q && (
            <div className="flex items-center gap-2 text-2xs">
              <span className="text-ink-400">搜索</span>
              <span className="chip font-medium">{q}</span>
              <button className="btn btn-ghost !py-0.5 !px-1.5 text-3xs"
                onClick={() => {
                  const n = filtersToParams(filters, "", page);
                  setSp(n);
                }}>
                清除
              </button>
            </div>
          )}

          {/* ---- 详细筛选 ---- */}
          <div className="grid grid-cols-3 gap-1.5">
            <select className="input !py-1 text-2xs" value={filters.domain}
              onChange={(e) => set("domain", e.target.value)}>
              <option value="">全部领域</option>
              {(facets.data?.domains as Facet[] | undefined)?.map((f) => (
                <option key={f.value} value={f.value}>{f.value}（{f.count}）</option>
              ))}
            </select>
            <select className="input !py-1 text-2xs" value={filters.region}
              onChange={(e) => set("region", e.target.value)}>
              <option value="">全部地区</option>
              {(facets.data?.regions as Facet[] | undefined)?.map((f) => (
                <option key={f.value} value={f.value}>{f.value}（{f.count}）</option>
              ))}
            </select>
            <select className="input !py-1 text-2xs" value={filters.value_tier}
              onChange={(e) => set("value_tier", e.target.value)}>
              {VALUE_TIERS.map((v) => <option key={v.v} value={v.v}>{v.label}</option>)}
            </select>
            <select className="input !py-1 text-2xs" value={filters.tier}
              onChange={(e) => set("tier", e.target.value)}>
              <option value="">全部来源等级</option>
              {["L1", "L2", "L3", "L4"].map((t) => <option key={t} value={t}>{t}</option>)}
            </select>
            <select className="input !py-1 text-2xs" value={filters.since_hours}
              onChange={(e) => set("since_hours", e.target.value)}>
              {WINDOWS.map((w) => <option key={w.v} value={w.v}>{w.label}</option>)}
            </select>
            <select className="input !py-1 text-2xs" value={filters.sort}
              onChange={(e) => set("sort", e.target.value)}>
              {SORTS.map((s) => <option key={s.v} value={s.v}>{s.label}</option>)}
            </select>
          </div>

          <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-2xs text-ink-500">
            <label className="flex items-center gap-1">
              <input type="checkbox" checked={filters.unread_only}
                onChange={(e) => set("unread_only", e.target.checked)} />
              只看未读
            </label>
            <span className="h-3 w-px bg-ink-200 dark:bg-ink-700" />
            <span className="text-3xs text-ink-400">密度</span>
            <div className="flex items-center rounded border border-ink-200 dark:border-ink-700 overflow-hidden">
              {([["compact", "紧凑"], ["summary", "摘要"]] as [Density, string][]).map(([v, label]) => (
                <button key={v}
                  className={`px-1.5 py-0.5 text-3xs ${density === v
                    ? "bg-accent text-white" : "text-ink-500 hover:bg-ink-100 dark:hover:bg-ink-800"}`}
                  onClick={() => setDensityPersist(v)}>
                  {label}
                </button>
              ))}
            </div>
            <span className="ml-auto flex items-center gap-1">
              <button className="btn !py-0.5 !px-1.5 text-3xs" onClick={saveFilters}
                title="把当前筛选保存到浏览器，下次进入自动套用">保存当前筛选</button>
              <button className="btn !py-0.5 !px-1.5 text-3xs" onClick={applySaved}>套用</button>
              <button className="btn btn-ghost !py-0.5 !px-1.5 text-3xs" onClick={clearSaved}>清除</button>
            </span>
          </div>
          <div className="flex items-center justify-between text-3xs text-ink-400">
            <span>{savedMsg ?? "筛选条件已写入 URL，可复制分享"}</span>
            <span className="flex items-center gap-1">
              <span className="kbd">j</span><span className="kbd">k</span> 选择
              <span className="kbd">s</span> 收藏
            </span>
          </div>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto">
          {list.isLoading && <Loading />}
          {list.error && <ErrorBox error={list.error} />}
          {list.data && list.data.items.length === 0 && (
            <Empty title={q ? "没有匹配的信息" : "当前筛选条件下没有信息"}
              hint={q
                ? "试试更短的关键词，或去掉筛选条件（中文支持 2 字以上子串检索）。"
                : "换一个质量 tab 或放宽筛选；历史补采/尚待分析需要单独的 tab 才看得到。"} />
          )}
          {items.length > 0 && (
            <ArticleList items={items} selectedId={selected} onSelect={setSelected}
              query={q} density={density} />
          )}
        </div>

        {list.data && list.data.pages > 1 && (
          <div className="flex items-center justify-between border-t border-ink-100 dark:border-ink-800 px-3 py-1.5 text-2xs text-ink-500">
            <button className="btn !py-0.5 !px-2 text-3xs" disabled={page <= 1}
              onClick={() => {
                const p = page - 1;
                setPage(p);
                setSp(filtersToParams(filters, q, p), { replace: true });
              }}>上一页</button>
            <span>{page} / {list.data.pages}</span>
            <button className="btn !py-0.5 !px-2 text-3xs" disabled={page >= list.data.pages}
              onClick={() => {
                const p = page + 1;
                setPage(p);
                setSp(filtersToParams(filters, q, p), { replace: true });
              }}>下一页</button>
          </div>
        )}
      </div>

      <div className="min-w-0 flex-1 bg-ink-50 dark:bg-ink-950">
        {selected ? (
          <ArticleDetailPane articleId={selected} onClose={() => setSelected(null)} />
        ) : (
          <Empty title="选择一条信息"
            hint="支持正文内查找、字号/宽度调整、沉浸阅读、收藏、笔记与 Markdown 导出。" />
        )}
      </div>
    </div>
  );
}
