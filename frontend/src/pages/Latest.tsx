import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api";
import ArticleList from "../components/ArticleList";
import ArticleDetailPane from "../components/ArticleDetail";
import { Empty, ErrorBox, Loading } from "../components/ui";
import { ArticleCard, Facet, Page } from "../types";

const SORTS = [
  { v: "time", label: "时间优先" },
  { v: "importance", label: "重要优先" },
  { v: "collected", label: "采集时间" },
];
const WINDOWS = [
  { v: "", label: "不限时间" },
  { v: "24", label: "24 小时" },
  { v: "72", label: "3 天" },
  { v: "168", label: "7 天" },
];

export default function Latest() {
  const [sp, setSp] = useSearchParams();
  const [selected, setSelected] = useState<number | null>(null);
  const [page, setPage] = useState(1);
  const [filters, setFilters] = useState({
    domain: sp.get("domain") ?? "",
    region: sp.get("region") ?? "",
    country: sp.get("country") ?? "",
    tier: sp.get("tier") ?? "",
    content_type: sp.get("content_type") ?? "",
    since_hours: sp.get("since_hours") ?? "168",
    sort: sp.get("sort") ?? "time",
    unread_only: sp.get("unread_only") === "1",
  });
  const q = sp.get("q") ?? "";
  const facets = useQuery({ queryKey: ["facets"], queryFn: api.facets, staleTime: 300_000 });

  useEffect(() => {
    setPage(1);
  }, [filters, q]);

  const params = useMemo(() => ({
    page, size: 40, sort: filters.sort, q: q || undefined,
    domain: filters.domain || undefined, region: filters.region || undefined,
    country: filters.country || undefined, tier: filters.tier || undefined,
    content_type: filters.content_type || undefined,
    since_hours: filters.since_hours || undefined,
    unread_only: filters.unread_only || undefined,
  }), [page, filters, q]);

  const list = useQuery<Page<ArticleCard>>({
    queryKey: ["articles", params],
    queryFn: () => api.articles(params),
  });

  const set = (k: keyof typeof filters, v: string | boolean) => {
    setFilters((f) => ({ ...f, [k]: v }));
    const next = new URLSearchParams(sp);
    if (v === "" || v === false) next.delete(k); else next.set(k, String(v));
    setSp(next, { replace: true });
  };

  return (
    <div className="flex h-full min-h-0">
      <div className="flex w-[420px] shrink-0 flex-col border-r border-ink-200 dark:border-ink-800">
        <div className="border-b border-ink-100 dark:border-ink-800 px-3 py-2 space-y-2">
          {q && (
            <div className="flex items-center gap-2 text-2xs">
              <span className="text-ink-400">搜索</span>
              <span className="chip font-medium">{q}</span>
              <button className="btn btn-ghost !py-0.5 !px-1.5 text-3xs"
                onClick={() => { const n = new URLSearchParams(sp); n.delete("q"); setSp(n); }}>
                清除
              </button>
              <span className="ml-auto text-ink-400">{list.data?.total ?? 0} 条结果</span>
            </div>
          )}
          <div className="grid grid-cols-2 gap-1.5">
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
            <select className="input !py-1 text-2xs" value={filters.tier}
              onChange={(e) => set("tier", e.target.value)}>
              <option value="">全部等级</option>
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
            <label className="flex items-center gap-1.5 text-2xs text-ink-500 px-1">
              <input type="checkbox" checked={filters.unread_only}
                onChange={(e) => set("unread_only", e.target.checked)} />
              只看未读
            </label>
          </div>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto">
          {list.isLoading && <Loading />}
          {list.error && <ErrorBox error={list.error} />}
          {list.data && list.data.items.length === 0 && (
            <Empty title={q ? "没有匹配的信息" : "当前筛选条件下没有信息"}
              hint={q ? "试试更短的关键词，或去掉筛选条件（中文支持 2 字以上子串检索）。"
                : "到「采集管理」运行采集，或在「信源库」添加更多订阅。"} />
          )}
          {list.data && list.data.items.length > 0 && (
            <ArticleList items={list.data.items} selectedId={selected} onSelect={setSelected} query={q} />
          )}
        </div>

        {list.data && list.data.pages > 1 && (
          <div className="flex items-center justify-between border-t border-ink-100 dark:border-ink-800 px-3 py-1.5 text-2xs text-ink-500">
            <button className="btn !py-0.5 !px-2 text-3xs" disabled={page <= 1}
              onClick={() => setPage((p) => p - 1)}>上一页</button>
            <span>{page} / {list.data.pages}</span>
            <button className="btn !py-0.5 !px-2 text-3xs" disabled={page >= list.data.pages}
              onClick={() => setPage((p) => p + 1)}>下一页</button>
          </div>
        )}
      </div>

      <div className="min-w-0 flex-1 bg-ink-50 dark:bg-ink-950">
        {selected ? (
          <ArticleDetailPane articleId={selected} onClose={() => setSelected(null)} />
        ) : (
          <Empty title="选择一条信息" hint="支持正文内查找、收藏、笔记与 Markdown 导出。" />
        )}
      </div>
    </div>
  );
}
