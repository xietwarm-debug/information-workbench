import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { api } from "../api";
import { SectionTitle } from "../components/ui";
import {
  ErrorBanner,
  LoadingSkeleton,
  MetricCard,
  PageHeader,
  SegmentedTabs,
} from "../components/UIPrimitives";
import SoundPreferences from "../components/SoundPreferences";
import SystemStatus from "../components/SystemStatus";
import { TABULAR_NUM_CLASS, formatNumber } from "../lib/format";
import { ThemeMode, useThemeMode } from "../lib/theme";

export default function Settings() {
  const qc = useQueryClient();
  const settings = useQuery({ queryKey: ["settings"], queryFn: api.settings });
  const health = useQuery({ queryKey: ["health"], queryFn: api.health });
  const stats = useQuery({ queryKey: ["stats"], queryFn: api.stats });
  const backups = useQuery({ queryKey: ["backups"], queryFn: api.backups });

  const { mode: theme, setTheme } = useThemeMode();
  const [msg, setMsg] = useState<string | null>(null);
  const [copiedPath, setCopiedPath] = useState(false);
  const [weights, setWeights] = useState<Record<string, number>>({});
  const [collection, setCollection] = useState<Record<string, unknown>>({});
  const [budget, setBudget] = useState({
    daily_token_limit: 800000,
    daily_cost_limit_usd: 2,
    enabled: false,
  });

  useEffect(() => {
    if (settings.data?.settings) {
      setWeights(settings.data.settings.scoring_weights ?? {});
      setCollection(settings.data.settings.collection ?? {});
      setBudget({
        daily_token_limit: settings.data.settings.ai?.daily_token_limit ?? 800000,
        daily_cost_limit_usd: settings.data.settings.ai?.daily_cost_limit_usd ?? 2,
        enabled: !!settings.data.settings.ai?.enabled,
      });
    }
  }, [settings.data]);

  const saveMut = useMutation({
    mutationFn: (payload: Record<string, unknown>) => api.saveSettings(payload),
    onSuccess: () => {
      setMsg("配置已保存并立即生效");
      qc.invalidateQueries({ queryKey: ["settings"] });
    },
    onError: (e: any) => setMsg("保存失败：" + (e?.message ?? "")),
  });

  const backupMut = useMutation({
    mutationFn: () => api.backup(),
    onSuccess: (r: any) => {
      setMsg(`在线备份完成：${r.backup}（${Math.round(r.size_bytes / 1024)} KB）`);
      qc.invalidateQueries({ queryKey: ["backups"] });
    },
    onError: (error) => setMsg("备份失败：" + error.message),
  });

  const copyDbPath = async (p: string) => {
    try {
      await navigator.clipboard.writeText(p);
      setCopiedPath(true);
      window.setTimeout(() => setCopiedPath(false), 1800);
    } catch {
      setMsg("复制失败，请选择并复制路径。")
    }
  };

  if (settings.isLoading) {
    return (
      <div className="mx-auto max-w-[1200px] p-4">
        <LoadingSkeleton variant="metrics" rows={4} />
      </div>
    );
  }
  if (settings.error) {
    return (
      <div className="mx-auto max-w-[1200px] p-4">
        <ErrorBanner error={settings.error} onRetry={() => settings.refetch()} />
      </div>
    );
  }

  const aiCfg = settings.data.ai ?? {};
  const env = settings.data.env ?? {};
  const dbPath = health.data?.db?.path || env.db_path || "—";

  return (
    <div className="settings-page mx-auto max-w-[1200px] space-y-5 p-4 lg:p-5">
      <PageHeader
        title="设置"
        subtitle="调整阅读偏好，备份工作台中的资料。"
        actions={
          msg && (
            <span role="status" className="rounded-md border border-emerald-500/35 bg-emerald-500/10 px-2.5 py-1 text-xs text-emerald-700 dark:text-emerald-300">
              {msg}
            </span>
          )
        }
      />

      {/* 外观主题与 Obsidian 导出 */}
      <section className="card p-4">
        <SectionTitle>外观与导出</SectionTitle>
        <div className="grid gap-4 md:grid-cols-2 text-xs">
          <div>
            <div className="mb-1.5 text-slate-500 dark:text-slate-400">界面配色模式</div>
            <SegmentedTabs<ThemeMode>
              value={theme}
              onChange={setTheme}
              items={[
                { key: "light", label: "浅色" },
                { key: "dark", label: "深色" },
                { key: "system", label: "跟随系统" },
              ]}
            />
          </div>
          <div>
            <div className="mb-1 text-slate-500 dark:text-slate-400">
              Obsidian 导出目录
            </div>
            <div
              className="truncate font-mono text-[11px] text-slate-700 dark:text-slate-200"
              title={env.obsidian_dir || "默认 data/exports"}
            >
              {env.obsidian_dir || "未设置（默认 data/exports）"}
            </div>
          </div>
        </div>
      </section>

      <SoundPreferences />

      {/* 在线备份 */}
      <section className="card p-4">
        <SectionTitle>资料备份</SectionTitle>
        <div className="flex flex-wrap items-center gap-2.5 text-xs">
          <button
            type="button"
            className="btn"
            onClick={() => backupMut.mutate()}
            disabled={backupMut.isPending}
          >
            {backupMut.isPending ? "备份中…" : "立即创建在线备份"}
          </button>
          <span className="text-slate-400">备份包含当前数据库中的文章、笔记和研究记录。</span>
        </div>
        <ul className="mt-2.5 space-y-1 font-mono text-[11px] text-slate-500">
          {(backups.data?.items ?? []).slice(0, 5).map((b: any) => (
            <li key={b.file} className="truncate">
              {b.file} · {Math.round(b.size_bytes / 1024)} KB
            </li>
          ))}
          {(backups.data?.items ?? []).length === 0 && (
            <li className="font-sans text-slate-400">暂无历史备份文件</li>
          )}
        </ul>
      </section>



      <div className="preference-note">
        <strong>AI 分析</strong>
        <p>{aiCfg.enabled && env.ai_key_present ? "已启用，可用于分析新材料。" : aiCfg.deployment_forced_disabled ? "当前部署已关闭 AI 调用。仍可阅读资料和查看历史报告。" : env.ai_key_present ? "当前未启用。仍可手动采集和阅读。" : "当前未配置模型密钥，可阅读原文和历史报告。"}</p>
      </div>
      <details className="atlas-disclosure"><summary>高级设置与运行状态</summary>
      <div className="space-y-5">
      <div className="grid grid-cols-2 gap-2.5 md:grid-cols-4">
        <MetricCard compact label="系统版本" value={`${health.data?.version ? "v" + health.data.version : "—"}`} tone="emerald" />
        <MetricCard
          compact
          label="数据库体积"
          value={`${Math.round((health.data?.db?.size_bytes ?? 0) / 1048576)} MB`}
          sublabel={health.data?.db?.integrity === "ok" ? "完整性正常" : health.data?.db?.integrity}
        />
        <MetricCard
          compact
          label="FTS5 全文索引"
          value={formatNumber(health.data?.db?.fts_rows)}
          sublabel="CJK trigram 混合分词"
        />
        <MetricCard
          compact
          label="后台调度器"
          value={health.data?.scheduler?.running ? "运行中" : "未启动"}
          tone={health.data?.scheduler?.running ? "emerald" : "slate"}
        />
      </div>

      {/* 数据库路径卡片（截断防溢出 + 一键复制） */}
      <div className="card flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-xs">
        <span className="text-slate-500 dark:text-slate-400">SQLite 数据库文件路径</span>
        <div className="flex min-w-0 items-center gap-2">
          <span
            title={dbPath}
            className="max-w-[460px] truncate font-mono text-[11px] text-slate-700 dark:text-slate-200"
          >
            {dbPath}
          </span>
          <button
            type="button"
            className="btn !py-0.5 !px-2 text-[11px]"
            onClick={() => copyDbPath(dbPath)}
          >
            {copiedPath ? "已复制" : "复制路径"}
          </button>
        </div>
      </div>

      {/* 运行态全景遥测 */}
      <SystemStatus />

      {/* AI 模型与预算护栏 */}
      <section className="card p-4">
        <SectionTitle>AI 模型与预算上限护栏（OpenAI 兼容接口）</SectionTitle>
        <div className="grid gap-4 md:grid-cols-2">
          <div className="space-y-1.5 text-xs text-slate-600 dark:text-slate-300">
            <div className="flex items-center justify-between gap-2">
              <span className="text-slate-400">API Base URL</span>
              <span className="truncate font-mono text-[11px] max-w-[300px]" title={env.ai_base_url}>
                {env.ai_base_url || "—"}
              </span>
            </div>
            <div className="flex items-center justify-between gap-2">
              <span className="text-slate-400">凭据状态</span>
              <span>{env.ai_key_present ? "已从环境变量加载（安全隔离）" : "未配置密钥"}</span>
            </div>
            <div>部署强制关闭：{aiCfg.deployment_forced_disabled ? "是" : "否"}；用户偏好：{aiCfg.requested_enabled ? "启用" : "关闭"}；实际调用：{aiCfg.enabled ? "启用" : "关闭"}</div>
            <div className="rounded-md border border-slate-100 bg-slate-50/70 p-2.5 text-[11px] leading-relaxed dark:border-slate-800 dark:bg-slate-950/50">
              <div className="font-medium text-slate-700 dark:text-slate-200 mb-1">分任务路由模型</div>
              <div>分类：{aiCfg.models?.classify || "—"}</div>
              <div>翻译：{aiCfg.models?.translate || "—"}</div>
              <div>摘要：{aiCfg.models?.summarize || "—"}</div>
              <div>评分：{aiCfg.models?.score || "—"}</div>
              <div>简报：{aiCfg.models?.brief || "—"}</div>
            </div>
          </div>

          <div className="space-y-2.5">
            <div>
              <label className="label mb-1 block">每日 Token 上限</label>
              <input
                className={clsx("input !py-1.5 text-xs font-mono", TABULAR_NUM_CLASS)}
                type="number"
                value={budget.daily_token_limit}
                onChange={(e) =>
                  setBudget({ ...budget, daily_token_limit: Number(e.target.value) })
                }
              />
            </div>
            <div>
              <label className="label mb-1 block">每日预算上限（USD / 折算额度）</label>
              <input
                className={clsx("input !py-1.5 text-xs font-mono", TABULAR_NUM_CLASS)}
                type="number"
                step="0.1"
                value={budget.daily_cost_limit_usd}
                onChange={(e) =>
                  setBudget({ ...budget, daily_cost_limit_usd: Number(e.target.value) })
                }
              />
            </div>
            <label className="flex items-center gap-2 text-xs text-slate-700 dark:text-slate-200 cursor-pointer">
              <input
                type="checkbox"
                disabled={aiCfg.deployment_forced_disabled}
                checked={budget.enabled}
                onChange={(e) => setBudget({ ...budget, enabled: e.target.checked })}
              />
              <span>启用 AI 自动分析流水线（需环境变量已配置密钥）</span>
            </label>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => saveMut.mutate({ ai: budget })}
              disabled={saveMut.isPending}
            >
              保存 AI 预算配置
            </button>
          </div>
        </div>
      </section>

      {/* 重要性评分权重 */}
      <section className="card p-4">
        <SectionTitle>重要性评分权重（保存时自动归一化）</SectionTitle>
        <div className="grid grid-cols-2 gap-2.5 md:grid-cols-4">
          {Object.entries(weights).map(([k, v]) => (
            <label key={k} className="text-xs">
              <span className="mb-1 block text-slate-500 dark:text-slate-400">{dimLabel(k)}</span>
              <input
                className={clsx("input !py-1 text-xs font-mono", TABULAR_NUM_CLASS)}
                type="number"
                value={v}
                onChange={(e) => setWeights({ ...weights, [k]: Number(e.target.value) })}
              />
            </label>
          ))}
        </div>
        <button
          type="button"
          className="btn mt-3"
          onClick={() => saveMut.mutate({ scoring_weights: weights })}
          disabled={saveMut.isPending}
        >
          保存评分权重
        </button>
      </section>

      {/* 采集参数 */}
      <section className="card p-4">
        <SectionTitle>采集并发与频率策略</SectionTitle>
        <div className="grid grid-cols-2 gap-2.5 text-xs md:grid-cols-3">
          {(
            [
              ["max_concurrency", "最大并发抓取数"],
              ["per_domain_interval_sec", "同域名最小间隔（秒）"],
              ["default_frequency_minutes", "默认订阅轮询周期（分钟）"],
              ["max_consecutive_failures", "连续失败熔断阈值"],
              ["max_body_fetch_per_run", "单轮正文抓取上限"],
            ] as [string, string][]
          ).map(([k, label]) => (
            <label key={k}>
              <span className="mb-1 block text-slate-500 dark:text-slate-400">{label}</span>
              <input
                className={clsx("input !py-1 text-xs font-mono", TABULAR_NUM_CLASS)}
                type="number"
                step="0.5"
                value={String(collection[k] ?? "")}
                onChange={(e) => setCollection({ ...collection, [k]: Number(e.target.value) })}
              />
            </label>
          ))}
          <label className="flex items-center gap-2 pt-5 cursor-pointer">
            <input
              type="checkbox"
              checked={!!collection.fetch_body}
              onChange={(e) => setCollection({ ...collection, fetch_body: e.target.checked })}
            />
            <span>自动抓取完整原文正文</span>
          </label>
        </div>
        <button
          type="button"
          className="btn mt-3"
          onClick={() => saveMut.mutate({ collection })}
          disabled={saveMut.isPending}
        >
          保存采集策略
        </button>
      </section>

      {/* 库内数据分布 */}
      <section className="card p-4">
        <SectionTitle>库内资产规模分布</SectionTitle>
        <div className="grid gap-4 md:grid-cols-2 text-xs">
          <div>
            <div className="mb-1.5 text-slate-500 dark:text-slate-400">机构按领域</div>
            <div className="flex flex-wrap gap-1.5">
              {(stats.data?.publishers_by_domain ?? []).slice(0, 12).map((d: any) => (
                <span key={d.domain} className={clsx("chip", TABULAR_NUM_CLASS)}>
                  {d.domain} {formatNumber(d.count)}
                </span>
              ))}
            </div>
          </div>
          <div>
            <div className="mb-1.5 text-slate-500 dark:text-slate-400">渠道与文章按来源等级</div>
            <div className="flex flex-wrap gap-1.5">
              {(stats.data?.channels_by_tier ?? []).map((d: any) => (
                <span key={`ch-${d.tier}`} className={clsx("chip", TABULAR_NUM_CLASS)}>
                  渠道 {d.tier} · {formatNumber(d.count)}
                </span>
              ))}
              {(stats.data?.articles_by_tier ?? []).map((d: any) => (
                <span key={`art-${d.tier}`} className={clsx("chip", TABULAR_NUM_CLASS)}>
                  文章 {d.tier} · {formatNumber(d.count)}
                </span>
              ))}
            </div>
          </div>
        </div>
      </section>
      </div></details>
    </div>
  );
}

function dimLabel(k: string): string {
  const m: Record<string, string> = {
    impact_scope: "影响范围",
    novelty: "新颖性",
    evidence_value: "证据价值",
    long_term_impact: "长期影响",
    uniqueness: "独特性",
    timeliness: "时效性",
    user_relevance: "相关度",
  };
  return m[k] ?? k;
}
