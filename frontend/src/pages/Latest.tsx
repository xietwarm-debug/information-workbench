import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { api } from "../api";
import ArticleList, { Density } from "../components/ArticleList";
import ArticleDetailPane from "../components/ArticleDetail";
import {
  EmptyState,
  ErrorBanner,
  LoadingSkeleton,
  MasterDetailShell,
  SegmentedTabs,
} from "../components/UIPrimitives";
import { QUALITY_TABS, QualityTab } from "../components/labels";
import { TABULAR_NUM_CLASS, formatNumber } from "../lib/format";
import { UNKNOWN_DOMAIN, UNKNOWN_DOMAIN_LABEL, isUnknownDomain, useControlledDomains } from "../lib/domains";
import { splitMaterials } from "../lib/materialView";
import { MaterialViewBar } from "../components/MaterialViewBar";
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
  const qc = useQueryClient();
  const [sp, setSp] = useSearchParams();
  const [selected, setSelected] = useState<number | null>(null);
  const [page, setPage] = useState(() => Number(sp.get("page") ?? 1) || 1);
  const [filters, setFilters] = useState<Filters>(() => readFilters(sp));
  const [density, setDensity] = useState<Density>(
    () => (localStorage.getItem(DENSITY_KEY) as Density) ?? "summary",
  );
  const [savedMsg, setSavedMsg] = useState<string | null>(null);
  // v0.6.2：默认可读一手材料视图（默认隐藏 未来/无正文/纯索引），一键可恢复全部
  const [showAllMaterials, setShowAllMaterials] = useState(false);
  const appliedSaved = useRef(false);
  const q = sp.get("q") ?? "";
  const facets = useQuery({ queryKey: ["facets"], queryFn: api.facets, staleTime: 300_000 });
  // 领域菜单：受控领域词表（不是机构站点域名）
  const domainFacets = useControlledDomains();
  const inUnknownDomain = filters.domain === UNKNOWN_DOMAIN;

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

  useEffect(() => {
    setPage(1);
  }, [filters, q]);

  const params = useMemo(
    () => ({
      page,
      // 「未分类」与领域筛选需要在前端做精确收敛，故取更大页
      size: filters.domain ? 200 : 40,
      sort: filters.sort,
      q: q || undefined,
      quality: filters.quality && filters.quality !== "all" ? filters.quality : undefined,
      value_tier: filters.value_tier || undefined,
      domain: filters.domain && filters.domain !== UNKNOWN_DOMAIN ? filters.domain : undefined,
      region: filters.region || undefined,
      country: filters.country || undefined,
      tier: filters.tier || undefined,
      content_type: filters.content_type || undefined,
      since_hours: filters.since_hours || undefined,
      unread_only: filters.unread_only || undefined,
    }),
    [page, filters, q],
  );

  const list = useQuery<Page<ArticleCard>>({
    queryKey: ["articles", params],
    queryFn: () => api.articles(params),
    enabled: !inUnknownDomain,
  });

  // 「未分类」：后端无该枚举（也无“主域为空”的过滤参数），前端在最近若干页内兜底识别
  const UNKNOWN_SCAN_PAGES = 5;
  const unknownList = useQuery<ArticleCard[]>({
    queryKey: ["articles", "unknown-domain"],
    enabled: inUnknownDomain,
    staleTime: 120_000,
    queryFn: async () => {
      const out: ArticleCard[] = [];
      for (let p = 1; p <= UNKNOWN_SCAN_PAGES; p += 1) {
        const res = (await api.articles({ page: p, size: 200, sort: "time" })) as Page<ArticleCard>;
        const pageItems = res.items ?? [];
        out.push(...pageItems.filter((a) => isUnknownDomain(a.domain)));
        if (pageItems.length < 200) break;
      }
      return out;
    },
  });

  const starMut = useMutation({
    mutationFn: (p: { id: number; starred: boolean }) => api.setState(p.id, { starred: p.starred }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["articles"] });
      qc.invalidateQueries({ queryKey: ["collections"] });
    },
  });

  const commit = useCallback(
    (next: Filters, nextQ = q, nextPage = 1) => {
      setFilters(next);
      setPage(nextPage);
      setSp(filtersToParams(next, nextQ, nextPage), { replace: true });
    },
    [q, setSp],
  );

  const set = (k: keyof Filters, v: string | boolean) => {
    const next = { ...filters, [k]: v } as Filters;
    commit(next, q, 1);
  };

  const rawItems = inUnknownDomain ? (unknownList.data ?? []) : (list.data?.items ?? []);
  // 领域筛选以「主域精确匹配」为准（后端 domain 参数含模糊匹配，可能放宽范围，这里做最终收敛）
  const baseItems = useMemo(() => {
    if (!filters.domain || inUnknownDomain) return rawItems;
    return rawItems.filter((a) => (a.domain ?? "") === filters.domain);
  }, [rawItems, filters.domain, inUnknownDomain]);
  // 默认可读一手材料视图：未来 / 无正文 / 纯索引条目默认隐藏（可一键恢复）
  const materials = useMemo(() => splitMaterials(baseItems, showAllMaterials), [baseItems, showAllMaterials]);
  const items = materials.visible;
  const listLoading = inUnknownDomain ? unknownList.isLoading : list.isLoading;
  const listError = inUnknownDomain ? unknownList.error : list.error;

  // 键盘导航：j / k 上下切换，s 收藏
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (
        t &&
        (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)
      ) {
        return;
      }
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
    setSavedMsg("已重置为全部信息流");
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

  return (
    <MasterDetailShell<ArticleCard>
      items={items}
      getKey={(a) => a.article_id}
      selectedKey={selected}
      onSelect={(k) => setSelected(Number(k))}
      autoSelectFirst={true}
      masterWidthClass="lg:w-[420px] xl:w-[450px]"
      masterHeader={
        <div className="space-y-2">
          <div className="flex items-center justify-between gap-2">
            <SegmentedTabs
              size="xs"
              value={activeTab}
              onChange={(v) => set("quality", v)}
              items={QUALITY_TABS.map((t) => ({ key: t.v, label: t.label }))}
            />
            <span className={clsx("shrink-0 font-mono text-[11px] text-slate-400", TABULAR_NUM_CLASS)}>
              {inUnknownDomain
                ? `${formatNumber(baseItems.length)} 条未分类`
                : list.data?.total != null
                  ? `${formatNumber(list.data.total)} 条`
                  : "—"}
            </span>
          </div>

          {q && (
            <div className="flex items-center gap-2 rounded bg-emerald-500/10 px-2 py-1 text-xs">
              <span className="text-slate-500 dark:text-slate-400">全文检索：</span>
              <span className="font-medium text-emerald-700 dark:text-emerald-300">{q}</span>
              <button
                type="button"
                className="ml-auto text-[11px] text-slate-500 hover:text-slate-900 dark:hover:text-slate-100"
                onClick={() => setSp(filtersToParams(filters, "", 1), { replace: true })}
              >
                × 清除关键词
              </button>
            </div>
          )}

          <div className="grid grid-cols-3 gap-1.5">
            <select
              data-testid="domain-select"
              className="input !py-1 text-[11px]"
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
            <select
              className="input !py-1 text-[11px]"
              value={filters.region}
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
              className="input !py-1 text-[11px]"
              value={filters.value_tier}
              onChange={(e) => set("value_tier", e.target.value)}
            >
              {VALUE_TIERS.map((v) => (
                <option key={v.v} value={v.v}>
                  {v.label}
                </option>
              ))}
            </select>
            <select
              className="input !py-1 text-[11px]"
              value={filters.tier}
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
              className="input !py-1 text-[11px]"
              value={filters.since_hours}
              onChange={(e) => set("since_hours", e.target.value)}
            >
              {WINDOWS.map((w) => (
                <option key={w.v} value={w.v}>
                  {w.label}
                </option>
              ))}
            </select>
            <select
              className="input !py-1 text-[11px]"
              value={filters.sort}
              onChange={(e) => set("sort", e.target.value)}
            >
              {SORTS.map((s) => (
                <option key={s.v} value={s.v}>
                  {s.label}
                </option>
              ))}
            </select>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500">
            <div className="flex items-center gap-2">
              <label className="inline-flex items-center gap-1 cursor-pointer">
                <input
                  type="checkbox"
                  checked={filters.unread_only}
                  onChange={(e) => set("unread_only", e.target.checked)}
                />
                <span>只看未读</span>
              </label>
              <div className="inline-flex overflow-hidden rounded border border-slate-200 dark:border-slate-700">
                {(
                  [
                    ["compact", "紧凑"],
                    ["summary", "摘要"],
                  ] as [Density, string][]
                ).map(([v, label]) => (
                  <button
                    key={v}
                    type="button"
                    className={clsx(
                      "px-1.5 py-0.5 text-[10px]",
                      density === v
                        ? "bg-emerald-600 text-white dark:bg-emerald-500 dark:text-slate-950"
                        : "text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800",
                    )}
                    onClick={() => setDensityPersist(v)}
                  >
                    {label}
                  </button>
                ))}
              </div>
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

          <div className="flex items-center justify-between text-[10px] text-slate-400">
            <span>{savedMsg ?? "筛选已同步 URL · 首次自动定位首条"}</span>
            <span className="inline-flex items-center gap-1">
              <kbd className="kbd">J</kbd>
              <kbd className="kbd">K</kbd> 切换
              <kbd className="kbd">S</kbd> 收藏
            </span>
          </div>

          {inUnknownDomain && (
            <div className="rounded bg-slate-100/80 px-2 py-1 text-[10px] leading-relaxed text-slate-500 dark:bg-slate-800/60 dark:text-slate-400">
              未分类＝主域为空或历史遗留的机构站点域名（如 www.gov.uk、carbonbrief.org）。已在展示层兜底归类，未改动原始数据；为免全库扫描，此处取最近 5 页（≤1000 条）内命中。
            </div>
          )}

          <MaterialViewBar
            total={baseItems.length}
            hiddenCount={materials.hiddenCount}
            counts={materials.counts}
            showAll={showAllMaterials}
            onChange={setShowAllMaterials}
          />
        </div>
      }
      renderMasterList={({ selectedKey }) => (
        <>
          {listLoading && <LoadingSkeleton variant="list" rows={7} className="p-3" />}
          {listError && (
            <ErrorBanner
              error={listError}
              onRetry={() => (inUnknownDomain ? unknownList.refetch() : list.refetch())}
              className="m-3"
            />
          )}
          {!listLoading && !listError && items.length === 0 && (
            <div className="p-4">
              {!showAllMaterials && baseItems.length > 0 ? (
                <EmptyState
                  compact
                  kind="filtered"
                  title="当前筛选下没有被判为可读的一手材料"
                  description={`已隐藏 ${materials.hiddenCount} 条预定未来 / 无正文 / 纯索引条目。材料仍在库中，可一键恢复查看。`}
                  action={
                    <button type="button" className="btn" onClick={() => setShowAllMaterials(true)}>
                      显示全部材料
                    </button>
                  }
                />
              ) : (
                <EmptyState
                  compact
                  kind="filtered"
                  title={q ? "没有匹配该关键词的信息" : "当前筛选条件下暂无条目"}
                  description={
                    q
                      ? "中文支持 2 字以上子串与双字检索，可尝试更短的词根或重置过滤条件。"
                      : "历史补采与尚待分析条目需在上方分段栏切换至对应视图查看。"
                  }
                  action={
                    <button type="button" className="btn" onClick={resetAll}>
                      重置全部筛选
                    </button>
                  }
                />
              )}
            </div>
          )}
          {items.length > 0 && (
            <ArticleList
              items={items}
              selectedId={selectedKey !== null ? Number(selectedKey) : null}
              onSelect={(id) => setSelected(id)}
              query={q}
              density={density}
            />
          )}
        </>
      )}
      masterFooter={
        !inUnknownDomain && list.data && list.data.pages > 1 ? (
          <div className="flex items-center justify-between text-xs text-slate-500">
            <button
              type="button"
              className="btn !py-0.5 !px-2 text-[11px]"
              disabled={page <= 1}
              onClick={() => {
                const p = page - 1;
                setPage(p);
                setSp(filtersToParams(filters, q, p), { replace: true });
              }}
            >
              上一页
            </button>
            <span className={clsx("font-mono", TABULAR_NUM_CLASS)}>
              {page} / {list.data.pages}
            </span>
            <button
              type="button"
              className="btn !py-0.5 !px-2 text-[11px]"
              disabled={page >= list.data.pages}
              onClick={() => {
                const p = page + 1;
                setPage(p);
                setSp(filtersToParams(filters, q, p), { replace: true });
              }}
            >
              下一页
            </button>
          </div>
        ) : undefined
      }
      renderDetail={(item) => (
        <ArticleDetailPane
          articleId={item.article_id}
          onClose={() => setSelected(null)}
        />
      )}
      overviewSummary={{
        eyebrow: "全球信息流与精读器",
        title: "暂未选中阅读条目",
        description: "左侧列表加载后会自动定位首条文章，支持字号、CJK 衬线/无衬线切换、全文高亮检索与 Markdown 导出。",
      }}
    />
  );
}
