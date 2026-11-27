import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { ErrorBox, Loading, SectionTitle, Stat } from "../components/ui";
import SystemStatus from "../components/SystemStatus";

export default function Settings() {
  const qc = useQueryClient();
  const settings = useQuery({ queryKey: ["settings"], queryFn: api.settings });
  const health = useQuery({ queryKey: ["health"], queryFn: api.health });
  const stats = useQuery({ queryKey: ["stats"], queryFn: api.stats });
  const backups = useQuery({ queryKey: ["backups"], queryFn: api.backups });
  const [msg, setMsg] = useState<string | null>(null);
  const [weights, setWeights] = useState<Record<string, number>>({});
  const [collection, setCollection] = useState<Record<string, unknown>>({});
  const [budget, setBudget] = useState({ daily_token_limit: 800000, daily_cost_limit_usd: 2, enabled: false });
  const [theme, setTheme] = useState(localStorage.getItem("iw-theme") || "system");

  useEffect(() => {
    if (settings.data?.settings) {
      setWeights(settings.data.settings.scoring_weights ?? {});
      setCollection(settings.data.settings.collection ?? {});
      setBudget({
        daily_token_limit: settings.data.settings.ai?.daily_token_limit ?? 800000,
        daily_cost_limit_usd: settings.data.settings.ai?.daily_cost_limit_usd ?? 2,
        enabled: !!settings.data.ai?.enabled,
      });
    }
  }, [settings.data]);

  const saveMut = useMutation({
    mutationFn: (payload: Record<string, unknown>) => api.saveSettings(payload),
    onSuccess: () => {
      setMsg("已保存");
      qc.invalidateQueries({ queryKey: ["settings"] });
    },
    onError: (e: any) => setMsg("保存失败：" + (e?.message ?? "")),
  });
  const backupMut = useMutation({
    mutationFn: () => api.backup(),
    onSuccess: (r: any) => {
      setMsg(`备份完成：${r.backup}（${Math.round(r.size_bytes / 1024)} KB）`);
      qc.invalidateQueries({ queryKey: ["backups"] });
    },
  });

  const applyTheme = (v: string) => {
    setTheme(v);
    localStorage.setItem("iw-theme", v);
    const dark = v === "dark" || (v === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches);
    document.documentElement.classList.toggle("dark", dark);
  };

  if (settings.isLoading) return <Loading />;
  if (settings.error) return <ErrorBox error={settings.error} />;

  const aiCfg = settings.data.ai ?? {};
  const env = settings.data.env ?? {};

  return (
    <div className="h-full overflow-y-auto p-4 space-y-4 max-w-[70rem]">
      <div className="flex items-center gap-2">
        <h1 className="text-sm font-semibold">系统设置</h1>
        {msg && <span className="text-2xs text-accent">{msg}</span>}
      </div>

      <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
        <Stat label="版本" value={health.data?.version ?? "—"} />
        <Stat label="数据库" value={`${Math.round((health.data?.db?.size_bytes ?? 0) / 1048576)} MB`}
          hint={health.data?.db?.integrity} />
        <Stat label="FTS 索引" value={health.data?.db?.fts_rows ?? "—"} hint="trigram 分词" />
        <Stat label="调度器" value={health.data?.scheduler?.running ? "运行中" : "未启动"} />
      </div>

      {/* ---- 系统状态：数据库 / 采集 / AI / 待分析 / 最新简报 / 质量分布（全部真实接口） ---- */}
      <SystemStatus />

      <div className="card p-3">
        <SectionTitle>AI 模型（OpenAI 兼容接口）</SectionTitle>
        <div className="grid gap-2 md:grid-cols-2">
          <div className="text-2xs space-y-1">
            <div>Base URL：<span className="font-mono">{env.ai_base_url}</span></div>
            <div>密钥：{env.ai_key_present ? "已配置（来自环境变量，不在前端显示）" : "未配置"}</div>
            <div>分任务模型：分类 {aiCfg.models?.classify} ｜ 翻译 {aiCfg.models?.translate} ｜
              摘要 {aiCfg.models?.summarize} ｜ 评分 {aiCfg.models?.score} ｜ 简报 {aiCfg.models?.brief}</div>
            <div className="text-ink-400">
              配置方式：在 .env 中设置 IW_AI_API_KEY / IW_AI_BASE_URL / IW_AI_ENABLED=true，
              然后重启后端。密钥不会出现在前端、日志或导出文件中。
            </div>
          </div>
          <div className="space-y-1.5">
            <label className="label">每日 token 上限</label>
            <input className="input !py-1 text-xs" type="number" value={budget.daily_token_limit}
              onChange={(e) => setBudget({ ...budget, daily_token_limit: Number(e.target.value) })} />
            <label className="label">每日费用上限（USD）</label>
            <input className="input !py-1 text-xs" type="number" step="0.1"
              value={budget.daily_cost_limit_usd}
              onChange={(e) => setBudget({ ...budget, daily_cost_limit_usd: Number(e.target.value) })} />
            <label className="flex items-center gap-1.5 text-2xs">
              <input type="checkbox" checked={budget.enabled}
                onChange={(e) => setBudget({ ...budget, enabled: e.target.checked })} />
              启用 AI 处理（仍需环境变量里有密钥）
            </label>
            <button className="btn btn-primary" onClick={() => saveMut.mutate({ ai: budget })}>
              保存 AI 设置
            </button>
          </div>
        </div>
      </div>

      <div className="card p-3">
        <SectionTitle>重要性评分权重（总和会归一化）</SectionTitle>
        <div className="grid grid-cols-2 gap-1.5 md:grid-cols-4">
          {Object.entries(weights).map(([k, v]) => (
            <label key={k} className="text-2xs">
              <span className="text-ink-500">{dimLabel(k)}</span>
              <input className="input !py-0.5 text-xs" type="number" value={v}
                onChange={(e) => setWeights({ ...weights, [k]: Number(e.target.value) })} />
            </label>
          ))}
        </div>
        <button className="btn mt-2" onClick={() => saveMut.mutate({ scoring_weights: weights })}>
          保存权重
        </button>
      </div>

      <div className="card p-3">
        <SectionTitle>采集设置</SectionTitle>
        <div className="grid grid-cols-2 gap-1.5 md:grid-cols-4 text-2xs">
          {["max_concurrency", "per_domain_interval_sec", "default_frequency_minutes",
            "max_consecutive_failures", "max_body_fetch_per_run"].map((k) => (
            <label key={k}>
              <span className="text-ink-500">{k}</span>
              <input className="input !py-0.5 text-xs" type="number" step="0.5"
                value={String(collection[k] ?? "")}
                onChange={(e) => setCollection({ ...collection, [k]: Number(e.target.value) })} />
            </label>
          ))}
          <label className="flex items-center gap-1.5 mt-4">
            <input type="checkbox" checked={!!collection.fetch_body}
              onChange={(e) => setCollection({ ...collection, fetch_body: e.target.checked })} />
            抓取原文正文
          </label>
        </div>
        <button className="btn mt-2" onClick={() => saveMut.mutate({ collection })}>保存采集设置</button>
      </div>

      <div className="card p-3">
        <SectionTitle>阅读与导出</SectionTitle>
        <div className="grid gap-2 md:grid-cols-2 text-2xs">
          <label>
            <span className="text-ink-500">主题</span>
            <select className="input !py-1 text-xs" value={theme} onChange={(e) => applyTheme(e.target.value)}>
              <option value="system">跟随系统</option>
              <option value="light">浅色</option>
              <option value="dark">深色</option>
            </select>
          </label>
          <div>
            <div className="text-ink-500">Obsidian 导出目录（env: IW_OBSIDIAN_DIR）</div>
            <div className="font-mono text-3xs break-all">{env.obsidian_dir || "未设置（默认 data/exports）"}</div>
          </div>
        </div>
      </div>

      <div className="card p-3">
        <SectionTitle>数据备份与恢复</SectionTitle>
        <div className="flex items-center gap-2 text-2xs">
          <button className="btn" onClick={() => backupMut.mutate()} disabled={backupMut.isPending}>
            {backupMut.isPending ? "备份中…" : "立即备份数据库"}
          </button>
          <span className="text-ink-400">使用 SQLite 在线备份 API（WAL 安全）</span>
        </div>
        <ul className="mt-2 space-y-1 text-3xs text-ink-500 font-mono">
          {(backups.data?.items ?? []).slice(0, 5).map((b: any) => (
            <li key={b.file}>{b.file} · {Math.round(b.size_bytes / 1024)} KB</li>
          ))}
          {(backups.data?.items ?? []).length === 0 && <li className="font-sans">还没有备份</li>}
        </ul>
        <div className="mt-1 text-3xs text-ink-400">
          恢复请用命令行：<span className="font-mono">python scripts/backup.py --restore &lt;file&gt;</span>
          （恢复会先自动备份当前库）
        </div>
      </div>

      <div className="card p-3">
        <SectionTitle>数据概况</SectionTitle>
        <div className="grid gap-2 md:grid-cols-2 text-2xs">
          <div>
            <div className="text-ink-500 mb-1">机构按领域</div>
            <div className="flex flex-wrap gap-1">
              {(stats.data?.publishers_by_domain ?? []).slice(0, 12).map((d: any) => (
                <span key={d.domain} className="chip">{d.domain}<span className="font-mono opacity-60">{d.count}</span></span>
              ))}
            </div>
          </div>
          <div>
            <div className="text-ink-500 mb-1">渠道按等级 / 文章按等级</div>
            <div className="flex flex-wrap gap-1">
              {(stats.data?.channels_by_tier ?? []).map((d: any) => (
                <span key={d.tier} className="chip">渠道 {d.tier}<span className="font-mono opacity-60">{d.count}</span></span>
              ))}
              {(stats.data?.articles_by_tier ?? []).map((d: any) => (
                <span key={d.tier} className="chip">文章 {d.tier}<span className="font-mono opacity-60">{d.count}</span></span>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

function dimLabel(k: string): string {
  const m: Record<string, string> = {
    impact_scope: "影响范围", novelty: "新颖性", evidence_value: "证据价值",
    long_term_impact: "长期影响", uniqueness: "独特性", timeliness: "时效性",
    user_relevance: "相关度",
  };
  return m[k] ?? k;
}
