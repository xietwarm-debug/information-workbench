import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { playReadingSound, soundEnabled } from "../lib/readingSound";
import { api } from "../api";
import ArticleList, { Density } from "../components/ArticleList";
import {
  EmptyState,
  ErrorBanner,
  LoadingSkeleton,
  SegmentedTabs,
} from "../components/UIPrimitives";
import { QUALITY_TABS, QualityTab } from "../components/labels";
import { formatNumber } from "../lib/format";
import { UNKNOWN_DOMAIN, UNKNOWN_DOMAIN_LABEL, useControlledDomains } from "../lib/domains";

import { MATERIAL_VIEWS, type MaterialView } from "../lib/materialView";
import { ArticleCard, Facet, Page } from "../types";

const SORTS = [
  { v: "time", label: "发布时间优先" },
  { v: "global", label: "全局重要度" },
  { v: "importance", label: "评分优先" },
  { v: "collected", label: "入库时间" },
];
const WINDOWS = [
  { v: "", label: "不限时间" },
  { v: "24", label: "近 24 小时" },
  { v: "72", label: "近 3 天" },
  { v: "168", label: "近 7 天" },
];
const VALUE_TIERS = [
  { v: "", label: "全部层级" },
  { v: "S,A", label: "S + A 高价值" },
  { v: "S", label: "仅 S 级" },
  { v: "A", label: "仅 A 级" },
  { v: "B", label: "仅 B 级" },
  { v: "C", label: "仅 C 级" },
  { v: "U", label: "仅 U（待判定）" },
];

const SAVED_KEY = "iw-filters-latest";
const DENSITY_KEY = "iw-density";

type Filters = {
  quality: string;
  value_tier: string;
  domain: string;
  region: string;
  country: string;
  tier: string;
  content_type: string;
  since_hours: string;
  sort: string;
  unread_only: boolean;
};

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
  const navigate = useNavigate();
  const [sp, setSp] = useSearchParams();

  const [page, setPage] = useState(() => Number(sp.get("page") ?? 1) || 1);
  const [filters, setFilters] = useState<Filters>(() => readFilters(sp));

  const [density, setDensity] = useState<Density>(
    () => (localStorage.getItem(DENSITY_KEY) as Density) ?? "summary",
  );
  const [savedMsg, setSavedMsg] = useState<string | null>(null);
  // 采用服务端材料分类，保留可分享的视图与页码。
  const requestedView = sp.get("material") || "readable";
  const materialView = Object.prototype.hasOwnProperty.call(MATERIAL_VIEWS, requestedView) ? requestedView as MaterialView : "readable";
  function setMaterialView(view: MaterialView) {
    const next = new URLSearchParams(sp);
    next.set("material", view);
    next.delete("page");
    setPage(1);
    setSp(next, { replace: true });
  }
  const appliedSaved = useRef(false);
  const q = sp.get("q") ?? "";
  const facets = useQuery({ queryKey: ["facets"], queryFn: api.facets, staleTime: 300_000 });
  // 领域菜单：受控领域词表（不是机构站点域名）
  const domainFacets = useControlledDomains();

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
        setSavedMsg("已自动套用上次保存的筛选");
      }
    } catch {
      /* ignore */
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);


  const params = useMemo(
    () => ({
      page,
      // 「未分类」与领域筛选需要在前端做精确收敛，故取更大页
      size: 40,
      domain_scope: "primary",
      material_view: materialView,
      sort: filters.sort,
      q: q || undefined,
      quality: filters.quality && filters.quality !== "all" ? filters.quality : undefined,
      value_tier: filters.value_tier || undefined,
      domain: filters.domain || undefined,
      region: filters.region || undefined,
      country: filters.country || undefined,
      tier: filters.tier || undefined,
      content_type: filters.content_type || undefined,
      since_hours: filters.since_hours || undefined,
      unread_only: filters.unread_only || undefined,
    }),
    [page, filters, q, materialView],
  );

  const list = useQuery<Page<ArticleCard>>({
    queryKey: ["articles", params],
    queryFn: () => api.articles(params),
  });

  const commit = useCallback(
    (next: Filters, nextQ = q, nextPage = 1) => {
      setFilters(next);
      setPage(nextPage);
      const params = filtersToParams(next, nextQ, nextPage);
      if(materialView !== "readable") params.set("material",materialView);
      setSp(params, {replace:true});
    },
    [q, setSp, materialView],
  );

  const set = (k: keyof Filters, v: string | boolean) => {
    const next = { ...filters, [k]: v } as Filters;
    commit(next, q, 1);
  };

  const items = list.data?.items ?? [];
  const materials = { hiddenCount: list.data?.material_summary?.hidden ?? 0,
    counts: list.data?.material_summary?.counts ?? {future: 0, no_body: 0, index: 0, nonprimary: 0} };
  const listLoading = list.isLoading;
  const listError = list.error;

  const saveFilters = () => {
    try {
      localStorage.setItem(SAVED_KEY, JSON.stringify({ ...filters, q }));
      setSavedMsg("已保存筛选条件");
    } catch {
      setSavedMsg("本地存储不可用");
    }
  };

  const resetAll = () => {
    localStorage.removeItem(SAVED_KEY);
    const clean: Filters = {
      quality: "all",
      value_tier: "",
      domain: "",
      region: "",
      country: "",
      tier: "",
      content_type: "",
      since_hours: "",
      sort: "time",
      unread_only: false,
    };
    commit(clean, "", 1);
    setSp(new URLSearchParams(), {replace:true});
    setSavedMsg("已清除筛选");
  };

  const setDensityPersist = (v: Density) => {
    setDensity(v);
    try {
      localStorage.setItem(DENSITY_KEY, v);
    } catch {
      /* ignore */
    }
  };

  const activeTab = (QUALITY_TABS.find((t) => t.v === filters.quality)?.v ?? "all") as QualityTab;

  const [search, setSearch] = useState(q);
  useEffect(() => setSearch(q), [q]);
  useEffect(() => { setFilters(readFilters(sp)); setPage(Number(sp.get("page")) || 1); }, [sp]);
  return <section className="folio-page"><div className="folio-wrap">
    <header className="folio-heading"><h1>发现</h1><p>按兴趣寻找材料，点开标题即可预览。</p></header>
    <form className="folio-search" onSubmit={event => { event.preventDefault(); commit(filters,search.trim(),1); }}>
      <input type="search" aria-label="搜索文章" placeholder="搜索标题、内容或关键词" value={search} onChange={event => setSearch(event.target.value)} />
      <button className="btn btn-primary">搜索</button>
    </form>
    <div className="folio-controls">
            <select
              data-testid="domain-select"
              className="input" aria-label="领域"
              title="只列出受控研究领域；机构站点域名一律归入「未分类」"
              value={filters.domain}
              onChange={(e) => set("domain", e.target.value)}
            >
              <option value="">全部领域</option>
              {domainFacets.items.map((f) => (
                <option key={f.value} value={f.value}>
                  {f.value}（{f.count}）
                </option>
              ))}
              {(domainFacets.unknownCount > 0 || filters.domain === UNKNOWN_DOMAIN) && (
                <option value={UNKNOWN_DOMAIN}>
                  {UNKNOWN_DOMAIN_LABEL}（{domainFacets.unknownCount}）
                </option>
              )}
            </select>
      <select className="input" aria-label="材料视图" value={materialView} onChange={e => setMaterialView(e.target.value as MaterialView)}>
        {Object.entries(MATERIAL_VIEWS).map(([v,label]) => <option key={v} value={v}>{label}</option>)}
      </select>
      <button className="btn" aria-label="切换列表密度" onClick={() => setDensityPersist(density === "compact" ? "summary":"compact")}>{density === "compact" ? "紧凑列表" : "舒适卡片"}</button>
    </div>
    <details className="folio-advanced"><summary>更多筛选与排序</summary>
      <SegmentedTabs size="xs" value={activeTab} onChange={v => set("quality",v)} items={QUALITY_TABS.map(t => ({key:t.v,label:t.label}))}/>
      <div className="folio-fields">

            <select
              className="input !py-1 text-sm"
              aria-label="地区" value={filters.region}
              onChange={(e) => set("region", e.target.value)}
            >
              <option value="">全部地区</option>
              {(facets.data?.regions as Facet[] | undefined)?.map((f) => (
                <option key={f.value} value={f.value}>
                  {f.value}（{f.count}）
                </option>
              ))}
            </select>
            <select
              className="input !py-1 text-sm"
              aria-label="价值层级" value={filters.value_tier}
              onChange={(e) => set("value_tier", e.target.value)}
            >
              {VALUE_TIERS.map((v) => (
                <option key={v.v} value={v.v}>
                  {v.label}
                </option>
              ))}
            </select>
            <select
              className="input !py-1 text-sm"
              aria-label="来源等级" value={filters.tier}
              onChange={(e) => set("tier", e.target.value)}
            >
              <option value="">全部来源</option>
              {["L1", "L2", "L3", "L4"].map((t) => (
                <option key={t} value={t}>
                  {t} 级信源
                </option>
              ))}
            </select>
            <select
              className="input !py-1 text-sm"
              aria-label="时间" value={filters.since_hours}
              onChange={(e) => set("since_hours", e.target.value)}
            >
              {WINDOWS.map((w) => (
                <option key={w.v} value={w.v}>
                  {w.label}
                </option>
              ))}
            </select>
            <select
              className="input !py-1 text-sm"
              aria-label="排序" value={filters.sort}
              onChange={(e) => set("sort", e.target.value)}
            >
              {SORTS.map((s) => (
                <option key={s.v} value={s.v}>
                  {s.label}
                </option>
              ))}
            </select>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 text-sm text-slate-500">
            <div className="flex items-center gap-2">
              <label className="inline-flex items-center gap-1 cursor-pointer">
                <input
                  type="checkbox"
                  checked={filters.unread_only}
                  onChange={(e) => set("unread_only", e.target.checked)}
                />
                <span>只看未读</span>
              </label>
            </div>

            <div className="flex items-center gap-1.5">
              <button type="button" className="hover:text-slate-800 dark:hover:text-slate-200" onClick={saveFilters}>
                保存视图
              </button>
              <span className="text-slate-300 dark:text-slate-700">·</span>
              <button type="button" className="hover:text-slate-800 dark:hover:text-slate-200" onClick={resetAll}>
                重置
              </button>
            </div>
          </div>

          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>{savedMsg ?? "预览快捷键"}</span>
            <span className="inline-flex items-center gap-1">
              <kbd className="kbd">J</kbd>
              <kbd className="kbd">K</kbd> 切换
              <kbd className="kbd">S</kbd> 收藏
            </span>
          </div>



      {materials.hiddenCount > 0 && <p className="folio-meta">当前视图隐藏了 {materials.hiddenCount} 条其他材料。</p>}
    </details>
    <div className="folio-results" aria-live="polite">{list.isLoading ? "正在查找…" : list.data ? `共 ${formatNumber(list.data.total)} 篇材料` : ""}{q && ` · “${q}”`}</div>
    {listLoading && <LoadingSkeleton variant="list" rows={5}/>}
    {listError && <ErrorBanner error={listError} onRetry={() => list.refetch()}/>}
    {!listLoading && !listError && !items.length && <EmptyState kind="filtered" title="没有找到符合条件的材料" description="尝试其他关键词，或扩大材料范围。" action={<button className="btn" onClick={() => materialView !== "all" ? setMaterialView("all") : resetAll()}>{materialView !== "all" ? "查看全部材料" : "清除筛选"}</button>} />}
    <ArticleList items={items} onSelect={id => navigate(`/article/${id}`)} onPreview={() => playReadingSound(soundEnabled())} query={q} density={density}/>
    {list.data && list.data.pages > 1 && <nav className="folio-paging" aria-label="文章分页">
      <button className="btn" disabled={page<=1} onClick={() => commit(filters,q,page-1)}>上一页</button>
      <span>{page} / {list.data.pages}</span>
      <button className="btn" disabled={page>=list.data.pages} onClick={() => commit(filters,q,page+1)}>下一页</button>
    </nav>}
  </div></section>;
}
