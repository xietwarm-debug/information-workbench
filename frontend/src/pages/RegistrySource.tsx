/**
 * frontend/src/pages/RegistrySource.tsx
 *
 * /sources/registry/:source_id —— 单个信息源的治理详情页
 *
 * 设计依据（architecture_frontend_v06.md §6.2）：
 * - 布局范式 B（文档流 + 12 栅格），1366×768 下取左 5 / 右 7 两栏；
 * - 六层身份（机构 / 发布主体 / 信源 / 渠道 / 分组 / 独立性键）如实呈现，
 *   缺失层显式标注「该层信息尚未登记」，绝不用上层字段推测填充；
 * - 治理动作（探测 / 暂停 / 恢复 / 编辑备注 / 变更分组）一律 `useMutation` → invalidate → 重拉，
 *   不做本地乐观假成功；反馈沿用 Collect.tsx 的页面局部 `msg` 条（本项目无 toast）；
 * - 探测历史、状态迁移、复核项、漂移事件各自三态（加载 / 空 / 错误），
 *   后端未启动或 503 时给出诚实诊断。
 */

import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { api } from "../api";
import {
  FOCUS_RING,
  SourceTabBar,
  registryErrorState,
} from "../components/source/sourceTabs";
import { ScoreBadge, SectionTitle } from "../components/ui";
import {
  EmptyState,
  ErrorBanner,
  LoadingSkeleton,
  PageHeader,
  SlideDrawer,
} from "../components/UIPrimitives";
import { TABULAR_NUM_CLASS, cleanSummary, cleanTitle, formatNumber, formatRelativeShanghai } from "../lib/format";
import {
  GROUP_REASON_META,
  TONE_STYLES,
  accessModeMeta,
  adapterNameLabel,
  degradationPathLabel,
  domainCategoryMeta,
  driftKindMeta,
  endpointKindMeta,
  groupReasonMeta,
  healthStateMeta,
  issueCodeMeta,
  issueSeverityMeta,
  licenseLabel,
  observedFormatMeta,
  pollIntervalLabel,
  publisherRoleMeta,
  qualityTierMeta,
  reviewStateMeta,
  robotsStatusLabel,
  sourceStatusMeta,
  transitionActorLabel,
} from "../lib/labels";
import type {
  RegistryProbeRun,
  RegistryQuality,
  RegistrySourceDetail,
  RegistrySourceDetailItem,
} from "../types";

const QUALITY_DIMS: { key: keyof RegistryQuality; label: string; hint: string }[] = [
  { key: "access", label: "接入可达", hint: "入口可访问、响应正常" },
  { key: "metadata", label: "元数据完整", hint: "标题 / 日期 / 链接等字段齐备" },
  { key: "freshness", label: "更新时效", hint: "发布与采集的时延" },
  { key: "authority", label: "权威性", hint: "一手发布或独立可核" },
  { key: "stability", label: "结构稳定", hint: "历史探测成功率与漂移程度" },
  { key: "legal", label: "法务合规", hint: "robots / 许可 / 授权" },
];

function httpText(code?: number | null): string {
  if (code === null || code === undefined) return "响应码未记录";
  if (code === 0) return "响应为空";
  return `HTTP ${code}`;
}

function boolText(v?: boolean | null): string {
  if (v === null || v === undefined) return "未判定";
  return v ? "通过" : "未通过";
}

function dimTone(pct: number): "emerald" | "blue" | "amber" | "rose" {
  if (pct >= 80) return "emerald";
  if (pct >= 60) return "blue";
  if (pct >= 40) return "amber";
  return "rose";
}

function QualityBars({ quality }: { quality?: RegistryQuality | null }) {
  const dims = QUALITY_DIMS.map((d) => {
    const raw = quality?.[d.key];
    const value = typeof raw === "number" ? raw : null;
    const pct = value === null ? null : Math.round(Math.max(0, Math.min(1, value)) * 100);
    return { ...d, pct };
  });

  return (
    <section className="card p-3.5" id="quality">
      <SectionTitle
        extra={
          <span className={clsx("flex items-center gap-1.5", TABULAR_NUM_CLASS)}>
            <ScoreBadge score={quality?.score} />
            {quality?.tier && (
              <span className={clsx("chip", TONE_STYLES[qualityTierMeta(quality.tier).tone].badge)}>
                {qualityTierMeta(quality.tier).label}
              </span>
            )}
          </span>
        }
      >
        质量分六维
      </SectionTitle>
      <div className="space-y-1.5">
        {dims.map((d) => (
          <div key={String(d.key)} title={d.hint}>
            <div className="flex items-center justify-between gap-2 text-[11px]">
              <span className="text-slate-600 dark:text-slate-300">{d.label}</span>
              <span className={clsx("font-mono text-slate-500 dark:text-slate-400", TABULAR_NUM_CLASS)}>
                {d.pct === null ? "未评分" : `${d.pct}%`}
              </span>
            </div>
            <div className="mt-0.5 h-1.5 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
              <div
                className={clsx("h-full rounded-full", d.pct === null ? "bg-slate-300 dark:bg-slate-700" : TONE_STYLES[dimTone(d.pct)].dot)}
                style={{ width: `${d.pct ?? 0}%` }}
              />
            </div>
          </div>
        ))}
      </div>
      <div className="mt-2 text-[10.5px] leading-relaxed text-slate-400 dark:text-slate-500">
        六个维度各自独立记录（0–100%），总分 0–100 与 A–E 等级由后端加权得出；未评分维度不参与推测。
      </div>
    </section>
  );
}

function LayerRow({ label, hint, values }: { label: string; hint: string; values: string[] }) {
  const present = values.filter((v) => Boolean(v && v.trim()));
  return (
    <div className="border-b border-slate-100 py-1.5 last:border-b-0 dark:border-slate-800">
      <div className="flex items-baseline justify-between gap-2">
        <span className="text-[11px] font-semibold text-slate-600 dark:text-slate-300">{label}</span>
        <span className="text-[10px] text-slate-400 dark:text-slate-500">{hint}</span>
      </div>
      {present.length === 0 ? (
        <div className="mt-0.5 text-[11px] text-amber-700 dark:text-amber-300">该层信息尚未登记</div>
      ) : (
        <div className={clsx("mt-0.5 flex flex-wrap items-center gap-1 text-[11px]", TABULAR_NUM_CLASS)}>
          {present.map((v, i) => (
            <span
              key={`${v}-${i}`}
              className={clsx("chip max-w-full truncate", i === 0 ? "" : "font-mono text-[10px]")}
              title={v}
            >
              {v}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

export default function RegistrySource() {
  const params = useParams<{ source_id: string }>();
  const sourceId = params.source_id ?? "";
  const nav = useNavigate();
  const qc = useQueryClient();

  const [msg, setMsg] = useState<{ tone: "ok" | "err"; text: string } | null>(null);
  const [drawer, setDrawer] = useState<null | "notes" | "group">(null);
  const [notesDraft, setNotesDraft] = useState("");
  const [groupDraft, setGroupDraft] = useState({
    source_group_id: "",
    group_reason: "",
    independence_key: "",
    reason: "",
  });

  const detail = useQuery<RegistrySourceDetail>({
    queryKey: ["source-registry-item", sourceId],
    queryFn: () => api.registrySource(sourceId),
    enabled: Boolean(sourceId),
  });

  const probeQ = useQuery<{ items: RegistryProbeRun[] }>({
    queryKey: ["source-probes", sourceId],
    queryFn: () => api.registryProbes(sourceId, 20),
    enabled: Boolean(sourceId),
    retry: false,
  });

  const src: RegistrySourceDetailItem | undefined = detail.data?.source;
  const identity = detail.data?.identity ?? null;

  useEffect(() => {
    if (src) {
      setNotesDraft(src.notes ?? "");
      setGroupDraft({
        source_group_id: src.source_group_id ?? "",
        group_reason: src.group_reason ?? "",
        independence_key: src.independence_key ?? "",
        reason: "",
      });
    }
  }, [src?.source_id, src?.notes, src?.source_group_id, src?.group_reason, src?.independence_key]);

  const refreshAll = () => {
    qc.invalidateQueries({ queryKey: ["source-registry-item", sourceId] });
    qc.invalidateQueries({ queryKey: ["source-probes", sourceId] });
    qc.invalidateQueries({ queryKey: ["source-registry"] });
  };

  const probeMut = useMutation({
    mutationFn: () => api.registryProbe(sourceId),
    onSuccess: (r: any) => {
      const res = r?.result ?? {};
      const failureText =
        typeof res.failure === "string"
          ? res.failure
          : res.failure
            ? [res.failure.stage, res.failure.reason].filter(Boolean).join(" / ")
            : "";
      const bits = [
        httpText(res.http_status),
        `观测格式 ${observedFormatMeta(res.observed_format).label}`,
        res.sample_count != null ? `样本 ${formatNumber(res.sample_count)} 条` : `样本未取得`,
        res.elapsed_ms != null ? `耗时 ${formatNumber(res.elapsed_ms)} ms` : "",
      ].filter(Boolean);
      setMsg({
        tone: failureText ? "err" : "ok",
        text: `${r?.cached ? "命中 15 分钟探测缓存" : "探测完成"}：${bits.join(" · ")}${
          failureText ? ` · 失败：${failureText}` : ""
        }`,
      });
      refreshAll();
    },
    onError: (e: any) => {
      const info = registryErrorState(e, "探测");
      setMsg({
        tone: "err",
        text: info.disabled
          ? "探测未执行：注册中心已关闭（REGISTRY_DISABLED）。"
          : info.notFound
            ? "探测未执行：后端尚未提供该探测接口或该信源不存在（HTTP 404），本页不会伪造探测结果。"
            : `探测未执行：${e?.message ?? "未知错误"}`,
      });
    },
  });

  const statusMut = useMutation({
    mutationFn: (next: string) => api.registryPatchSource(sourceId, { status: next }),
    onSuccess: (r: any) => {
      const changed = Array.isArray(r?.changed) ? r.changed.join("、") : "status";
      setMsg({ tone: "ok", text: `治理状态已更新（变更字段：${changed}），状态历史已追加审计记录。` });
      refreshAll();
    },
    onError: (e: any) =>
      setMsg({ tone: "err", text: `状态变更被拒绝：${e?.message ?? "未知错误"}` }),
  });

  const patchMut = useMutation({
    mutationFn: (payload: Record<string, unknown>) => api.registryPatchSource(sourceId, payload),
    onSuccess: (r: any) => {
      const changed = Array.isArray(r?.changed) ? r.changed.join("、") : "字段";
      setMsg({ tone: "ok", text: `已保存（变更字段：${changed}）。` });
      setDrawer(null);
      refreshAll();
    },
    onError: (e: any) =>
      setMsg({ tone: "err", text: `保存失败：${e?.message ?? "未知错误"}` }),
  });

  const probeRuns = useMemo<RegistryProbeRun[]>(() => {
    const fromEndpoint = probeQ.data?.items;
    if (fromEndpoint && fromEndpoint.length) return fromEndpoint.slice(0, 20);
    return (detail.data?.probes ?? []).slice(0, 20);
  }, [probeQ.data, detail.data]);

  const errState = detail.error ? registryErrorState(detail.error, "该信源") : null;

  if (detail.isLoading && !detail.data) {
    return (
      <div className="flex h-full min-h-0 flex-col">
        <SourceTabBar value="registry" />
        <div className="mx-auto w-full max-w-[1480px] flex-1 overflow-y-auto p-4 lg:p-5">
          <LoadingSkeleton variant="detail" label="载入信源详情…" />
        </div>
      </div>
    );
  }

  if (detail.error && errState) {
    return (
      <div className="flex h-full min-h-0 flex-col">
        <SourceTabBar value="registry" />
        <div className="mx-auto w-full max-w-[1480px] flex-1 space-y-3 overflow-y-auto p-4 lg:p-5">
          <ErrorBanner error={detail.error} title={errState.title} onRetry={() => detail.refetch()} />
          <p className="text-[11px] text-slate-500 dark:text-slate-400">{errState.hint}</p>
          <button type="button" className={clsx("btn", FOCUS_RING)} onClick={() => nav("/sources/registry")}>
            ← 返回注册中心
          </button>
        </div>
      </div>
    );
  }

  if (!src) {
    return (
      <div className="flex h-full min-h-0 flex-col">
        <SourceTabBar value="registry" />
        <div className="mx-auto w-full max-w-[1480px] flex-1 overflow-y-auto p-4 lg:p-5">
          <EmptyState
            kind="empty"
            title="信源不存在"
            description="后端未返回该 source_id 的记录：可能已被合并、退役或标识拼写有误。本页不展示任何推测内容。"
            action={
              <button type="button" className={clsx("btn", FOCUS_RING)} onClick={() => nav("/sources/registry")}>
                返回注册中心
              </button>
            }
          />
        </div>
      </div>
    );
  }

  const statusMeta = sourceStatusMeta(src.status);
  const healthMeta = healthStateMeta(src.health?.state);
  // 状态机白名单（与后端 service.STATUS_TRANSITIONS 对齐；后端仍是唯一权威）：
  // suspended/degraded → active，dead/likely_dead → verified，其余状态只做提示不做伪造迁移。
  const suspendAllowed = ["verified", "active", "degraded"].includes(src.status ?? "");
  const resumeTarget = src.status === "dead" || src.status === "likely_dead" ? "verified" : "active";
  const resumeAllowed = ["suspended", "degraded", "dead", "likely_dead"].includes(src.status ?? "");

  /**
   * 分组变更载荷：仅提交真正变化的字段；修改 independence_key 必须附理由（后端 422 REASON_REQUIRED），
   * 因此缺少理由时直接返回 null 让提交按钮保持禁用，而不是发出一次必然失败的请求。
   */
  const current = src;
  const groupPayload: Record<string, unknown> | null = (() => {
    const payload: Record<string, unknown> = {};
    const gid = groupDraft.source_group_id.trim();
    const key = groupDraft.independence_key.trim();
    if (gid && gid !== (current.source_group_id ?? "")) payload.source_group_id = gid;
    if (groupDraft.group_reason && groupDraft.group_reason !== (current.group_reason ?? "")) {
      payload.group_reason = groupDraft.group_reason;
    }
    if (key && key !== (current.independence_key ?? "")) payload.independence_key = key;
    if (Object.keys(payload).length === 0) return null;
    if (payload.independence_key && !groupDraft.reason.trim()) return null;
    if (groupDraft.reason.trim()) payload.reason = groupDraft.reason.trim();
    return payload;
  })();

  return (
    <div className="flex h-full min-h-0 flex-col">
      <SourceTabBar value="registry" />

      <div className="mx-auto w-full max-w-[1480px] flex-1 space-y-3 overflow-y-auto p-4 lg:p-5">
        <PageHeader
          compact
          eyebrow="信源身份与治理台账 · SOURCE IDENTITY"
          title={src.display_name}
          subtitle={
            <span className={clsx("flex flex-wrap items-center gap-1.5", TABULAR_NUM_CLASS)}>
              <span className="font-mono text-[11px] text-slate-500">{src.source_id}</span>
              <span>·</span>
              <span>{cleanTitle(src.organization_name || "机构未登记")}</span>
              <span>·</span>
              <span>{domainCategoryMeta(src.domain_category).label}</span>
            </span>
          }
          badges={
            <>
              <span className={clsx("chip", TONE_STYLES[statusMeta.tone].badge)} title={statusMeta.desc}>
                {statusMeta.label}
              </span>
              <span className={clsx("chip", TONE_STYLES[healthMeta.tone].badge)} title={healthMeta.desc}>
                运行 {healthMeta.label}
              </span>
              <ScoreBadge score={src.quality?.score} />
              {src.needs_manual_review && (
                <span className={clsx("chip", TONE_STYLES.amber.badge)}>待人工复核</span>
              )}
            </>
          }
          actions={
            <>
              <button
                type="button"
                className={clsx("btn", FOCUS_RING)}
                onClick={() => nav("/sources/registry")}
              >
                ← 返回列表
              </button>
              <button
                type="button"
                className={clsx("btn btn-primary", FOCUS_RING)}
                onClick={() => probeMut.mutate()}
                disabled={probeMut.isPending}
              >
                {probeMut.isPending ? "探测中…" : "立即探测"}
              </button>
            </>
          }
        />

        {msg && (
          <div
            role="status"
            className={clsx(
              "rounded-lg border px-3 py-2 text-xs",
              msg.tone === "ok"
                ? "border-emerald-500/30 bg-emerald-50/70 text-emerald-800 dark:bg-emerald-950/25 dark:text-emerald-200"
                : "border-rose-500/35 bg-rose-50/90 text-rose-800 dark:bg-rose-950/35 dark:text-rose-200",
            )}
          >
            {msg.text}
          </div>
        )}

        {/* ---- 治理动作条 ---- */}
        <section className="card flex flex-wrap items-center gap-1.5 p-2.5">
          <span className="mr-1 text-[11px] font-medium text-slate-400 dark:text-slate-500">治理动作：</span>
          <button
            type="button"
            className={clsx("btn !py-1", FOCUS_RING)}
            onClick={() => statusMut.mutate("suspended")}
            disabled={statusMut.isPending || !suspendAllowed}
            title={
              suspendAllowed
                ? "把该信源置为「人工暂停」，保留历史证据"
                : `当前状态「${statusMeta.label}」不在状态机允许的暂停路径上（仅 verified / active / degraded 可直接暂停）`
            }
          >
            暂停采集
          </button>
          <button
            type="button"
            className={clsx("btn !py-1", FOCUS_RING)}
            onClick={() => statusMut.mutate(resumeTarget)}
            disabled={statusMut.isPending || !resumeAllowed}
            title={
              resumeAllowed
                ? `恢复为「${sourceStatusMeta(resumeTarget).label}」（需符合后端状态机白名单）`
                : `当前状态「${statusMeta.label}」无需恢复，或需先走探测 → 核验路径`
            }
          >
            恢复启用
          </button>
          <button
            type="button"
            className={clsx("btn !py-1", FOCUS_RING)}
            onClick={() => setDrawer("notes")}
          >
            编辑备注
          </button>
          <button
            type="button"
            className={clsx("btn !py-1", FOCUS_RING)}
            onClick={() => setDrawer("group")}
          >
            变更分组
          </button>
          {src.endpoint && (
            <a
              className={clsx("btn !py-1", FOCUS_RING)}
              href={src.endpoint}
              target="_blank"
              rel="noreferrer noopener"
            >
              打开入口 ↗
            </a>
          )}
          <span className={clsx("ml-auto text-[10.5px] text-slate-400", TABULAR_NUM_CLASS)}>
            最近更新 {src.updated_at ? formatRelativeShanghai(src.updated_at) : "未记录"} ·
            状态变更 {src.status_changed_at ? formatRelativeShanghai(src.status_changed_at) : "未记录"}
          </span>
        </section>

        <div className="grid gap-3 lg:grid-cols-12">
          {/* ---- 左栏：身份 + 接入 + 质量 ---- */}
          <div className="space-y-3 lg:col-span-5">
            <section className="card p-3.5" id="identity">
              <SectionTitle extra={<span className="text-[10px] text-slate-400">六层 · 独立呈现</span>}>
                六层身份
              </SectionTitle>
              <div>
                <LayerRow
                  label="① 机构层"
                  hint="独立计数的实体归属"
                  values={[
                    identity?.organization?.display_name ?? src.organization_name ?? "",
                    identity?.organization?.organization_id ?? src.organization_id ?? "",
                    identity?.organization?.independence_key
                      ? `独立性键 ${identity.organization.independence_key}`
                      : "",
                    identity?.organization?.source_count != null
                      ? `该机构登记 ${formatNumber(identity.organization.source_count)} 个信源`
                      : "",
                  ]}
                  />
                <LayerRow
                  label="② 发布主体层"
                  hint="一手 / 索引 / 转载角色"
                  values={[
                    identity?.publisher?.display_name ?? src.publisher_name ?? "",
                    identity?.publisher?.publisher_id ?? src.publisher_id ?? "",
                    publisherRoleMeta(identity?.publisher?.role ?? src.publisher_role).label,
                  ]}
                />
                <LayerRow
                  label="③ 信源层"
                  hint="台账主键与规范名称"
                  values={[src.display_name, src.source_id, src.country ?? ""]}
                />
                <LayerRow
                  label="④ 渠道层"
                  hint="入口地址与观测格式"
                  values={[
                    endpointKindMeta(src.endpoint_kind).label,
                    observedFormatMeta(src.observed_format).label,
                    src.endpoint ?? "",
                  ]}
                />
                <LayerRow
                  label="⑤ 分组层"
                  hint="同源多渠道归并理由"
                  values={[
                    identity?.group?.source_group_id ?? src.source_group_id ?? "",
                    groupReasonMeta(identity?.group?.reason ?? src.group_reason).label,
                    identity?.group?.members?.length
                      ? `组内 ${formatNumber(identity.group.members.length)} 个信源`
                      : "",
                  ]}
                />
                <LayerRow
                  label="⑥ 独立性键"
                  hint="弱信号去重口径"
                  values={[
                    src.independence_key ?? "",
                    identity?.organization?.homepage ?? "",
                  ]}
                />
              </div>
              {identity?.group?.members && identity.group.members.length > 1 && (
                <div className="mt-2 border-t border-slate-100 pt-2 dark:border-slate-800">
                  <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                    同组其他信源
                  </div>
                  <ul className="mt-1 space-y-0.5">
                    {identity.group.members
                      .filter((m) => m.source_id !== src.source_id)
                      .map((m) => (
                        <li key={m.source_id} className="truncate text-[11px]">
                          <Link
                            className={clsx("text-emerald-700 hover:underline dark:text-emerald-400", FOCUS_RING)}
                            to={`/sources/registry/${encodeURIComponent(m.source_id)}`}
                          >
                            {cleanTitle(m.display_name ?? m.source_id)}
                          </Link>
                        </li>
                      ))}
                  </ul>
                </div>
              )}
            </section>

            <section className="card p-3.5" id="access">
              <SectionTitle>接入方式与适配器</SectionTitle>
              <dl className={clsx("grid grid-cols-2 gap-x-3 gap-y-1 text-[11px]", TABULAR_NUM_CLASS)}>
                <div>
                  <dt className="label">接入方式</dt>
                  <dd>{accessModeMeta(src.access_mode).label}</dd>
                </div>
                <div>
                  <dt className="label">入口类型</dt>
                  <dd>{endpointKindMeta(src.endpoint_kind).label}</dd>
                </div>
                <div>
                  <dt className="label">适配器</dt>
                  <dd>{adapterNameLabel(src.adapter?.name)}</dd>
                </div>
                <div>
                  <dt className="label">降级路径</dt>
                  <dd>{degradationPathLabel(src.adapter?.degradation_path)}</dd>
                </div>
                <div>
                  <dt className="label">最小间隔</dt>
                  <dd>
                    {src.rate_policy?.min_interval_s != null
                      ? `${formatNumber(src.rate_policy.min_interval_s, 1)} 秒`
                      : "未登记"}
                  </dd>
                </div>
                <div>
                  <dt className="label">建议轮询</dt>
                  <dd>{pollIntervalLabel(src.rate_policy?.recommended_poll)}</dd>
                </div>
                <div>
                  <dt className="label">robots</dt>
                  <dd>{robotsStatusLabel(src.legal?.robots_status)}</dd>
                </div>
                <div>
                  <dt className="label">许可</dt>
                  <dd>{licenseLabel(src.legal?.license)}</dd>
                </div>
              </dl>
              {src.auth_notes && (
                <div className="mt-2 text-[11px] text-slate-600 dark:text-slate-300">
                  鉴权说明：{cleanSummary(src.auth_notes, 200)}
                </div>
              )}
              {(src.alt_endpoints?.length ?? 0) > 0 && (
                <div className="mt-2">
                  <div className="label">备用入口</div>
                  <ul className="mt-0.5 space-y-0.5">
                    {src.alt_endpoints?.slice(0, 5).map((u) => (
                      <li key={u} className="truncate">
                        <a
                          className={clsx("font-mono text-[10.5px] text-emerald-700 hover:underline dark:text-emerald-400", FOCUS_RING)}
                          href={u}
                          target="_blank"
                          rel="noreferrer noopener"
                          title={u}
                        >
                          {u}
                        </a>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {(src.evidence?.length ?? 0) > 0 && (
                <div className="mt-2 border-t border-slate-100 pt-2 dark:border-slate-800">
                  <div className="label">可点击证据</div>
                  <ul className="mt-0.5 space-y-0.5">
                    {src.evidence?.slice(0, 6).map((u) => (
                      <li key={u} className="truncate">
                        <a
                          className={clsx("font-mono text-[10.5px] text-emerald-700 hover:underline dark:text-emerald-400", FOCUS_RING)}
                          href={u}
                          target="_blank"
                          rel="noreferrer noopener"
                          title={u}
                        >
                          {u}
                        </a>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {src.notes && (
                <div className="mt-2 rounded-md border border-slate-200/80 bg-slate-50/70 px-2 py-1.5 text-[11px] text-slate-600 dark:border-slate-800 dark:bg-slate-950/40 dark:text-slate-300">
                  备注：{cleanSummary(src.notes, 300)}
                </div>
              )}
            </section>

            <QualityBars quality={src.quality} />
          </div>

          {/* ---- 右栏：探测 / 状态 / 复核 / 漂移 ---- */}
          <div className="space-y-3 lg:col-span-7">
            <section className="card p-3.5" id="probes">
              <SectionTitle
                extra={
                  <span className={clsx("text-[10px] text-slate-400", TABULAR_NUM_CLASS)}>
                    最近 {probeRuns.length} 次（上限 20 条）
                  </span>
                }
              >
                探测历史
              </SectionTitle>
              {probeQ.error && !probeRuns.length && (
                <div className="text-[11px] text-amber-700 dark:text-amber-300">
                  探测历史接口未返回数据（{probeQ.error instanceof Error ? probeQ.error.message : "未知异常"}）。
                </div>
              )}
              {probeQ.isLoading && !probeRuns.length && <LoadingSkeleton variant="list" rows={3} />}
              {!probeQ.isLoading && probeRuns.length === 0 && (
                <EmptyState
                  compact
                  kind="unconfigured"
                  title="尚无探测记录"
                  description="该信源尚未执行程序化探测。点击页首「立即探测」会在限速规则内同步执行一次。"
                />
              )}
              <ol className="space-y-1.5">
                {probeRuns.map((run, i) => (
                  <li
                    key={`${run.tested_at ?? "t"}-${run.probe_run_id ?? i}`}
                    className="rounded-md border border-slate-100 px-2.5 py-1.5 dark:border-slate-800"
                  >
                    <div className={clsx("flex flex-wrap items-center gap-1.5 text-[11px]", TABULAR_NUM_CLASS)}>
                      <span className="font-mono text-slate-500 dark:text-slate-400">
                        {run.tested_at ? formatRelativeShanghai(run.tested_at) : "时间未载明"}
                      </span>
                      <span
                        className={clsx(
                          "chip",
                          run.http_status && run.http_status >= 200 && run.http_status < 400
                            ? TONE_STYLES.emerald.badge
                            : TONE_STYLES.rose.badge,
                        )}
                      >
                        {httpText(run.http_status)}
                      </span>
                      <span className="chip">样本 {run.sample_count != null ? formatNumber(run.sample_count) : "—"} 条</span>
                      <span className="chip">正文 {run.text_chars != null ? formatNumber(run.text_chars) : "—"} 字</span>
                      <span className="chip">耗时 {run.elapsed_ms != null ? formatNumber(run.elapsed_ms) : "—"} ms</span>
                      {run.date_available != null && <span className="chip">日期{boolText(run.date_available)}</span>}
                      {run.lts_stable != null && <span className="chip">长期稳定{boolText(run.lts_stable)}</span>}
                    </div>
                    {run.failure_reason && (
                      <div className="mt-0.5 text-[10.5px] text-rose-600 dark:text-rose-400">
                        失败阶段：{run.failure_stage ?? "未标注"} · {run.failure_reason}
                      </div>
                    )}
                  </li>
                ))}
              </ol>
            </section>

            <section className="card p-3.5" id="transitions">
              <SectionTitle
                extra={
                  <span className={clsx("text-[10px] text-slate-400", TABULAR_NUM_CLASS)}>
                    {(detail.data?.status_history?.length ?? 0)} 条
                  </span>
                }
              >
                状态迁移记录
              </SectionTitle>
              {(detail.data?.status_history?.length ?? 0) === 0 ? (
                <EmptyState
                  compact
                  kind="empty"
                  title="尚无状态迁移"
                  description="该信源仍在初始状态，或迁移审计尚未开启。此处不补造历史。"
                />
              ) : (
                <ul className="space-y-1">
                  {detail.data?.status_history?.map((t, i) => {
                    const fromMeta = sourceStatusMeta(t.from);
                    const toMeta = sourceStatusMeta(t.to);
                    return (
                      <li
                        key={`${t.at ?? "t"}-${i}`}
                        className={clsx("flex flex-wrap items-center gap-1.5 text-[11px]", TABULAR_NUM_CLASS)}
                      >
                        <span className={clsx("chip", TONE_STYLES[fromMeta.tone].badge)}>{fromMeta.label}</span>
                        <span className="text-slate-400">→</span>
                        <span className={clsx("chip", TONE_STYLES[toMeta.tone].badge)}>{toMeta.label}</span>
                        <span className="font-mono text-slate-500 dark:text-slate-400">
                          {t.at ? formatRelativeShanghai(t.at) : "时间未载明"}
                        </span>
                        <span className="chip">{transitionActorLabel(t.by)}</span>
                        {t.reason && <span className="text-slate-500 dark:text-slate-400">{t.reason}</span>}
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>

            <section className="card p-3.5" id="review">
              <SectionTitle
                extra={
                  <Link className={clsx("text-[11px] text-emerald-700 hover:underline dark:text-emerald-400", FOCUS_RING)} to="/sources/review">
                    前往人工复核队列 →
                  </Link>
                }
              >
                复核项
              </SectionTitle>
              {(detail.data?.review_items?.length ?? 0) === 0 ? (
                <EmptyState
                  compact
                  kind="empty"
                  title="当前没有待处理复核项"
                  description="校验规则未对该信源提出问题；如日后出现字段冲突或证据缺失，会在此列出。"
                />
              ) : (
                <ul className="space-y-1">
                  {detail.data?.review_items?.map((item) => {
                    const sev = issueSeverityMeta(item.severity);
                    const code = issueCodeMeta(item.code);
                    return (
                      <li
                        key={item.item_id}
                        className="rounded-md border border-slate-100 px-2.5 py-1.5 text-[11px] dark:border-slate-800"
                      >
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className={clsx("chip", TONE_STYLES[sev.tone].badge)}>{sev.label}</span>
                          <span className="chip" title={item.code ?? undefined}>
                            {code.label}
                          </span>
                          <span className="chip">#{item.item_id}</span>
                          <span className={clsx("chip", TONE_STYLES[reviewStateMeta(item.state).tone].badge)}>
                            {reviewStateMeta(item.state).label}
                          </span>
                        </div>
                        <div className="mt-0.5 text-slate-600 dark:text-slate-300">
                          {item.message ?? "无详细说明"}
                        </div>
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>

            <section className="card p-3.5" id="drift">
              <SectionTitle
                extra={
                  <span className={clsx("text-[10px] text-slate-400", TABULAR_NUM_CLASS)}>
                    {(detail.data?.drift_events?.length ?? 0)} 条
                  </span>
                }
              >
                漂移事件
              </SectionTitle>
              {(detail.data?.drift_events?.length ?? 0) === 0 ? (
                <EmptyState
                  compact
                  kind="empty"
                  title="未发现漂移"
                  description="最近探测的格式、条目数与正文长度均在上次基线范围内。"
                />
              ) : (
                <ul className="space-y-1">
                  {detail.data?.drift_events?.map((d, i) => {
                    const meta = driftKindMeta(d.kind);
                    return (
                      <li
                        key={`${d.at ?? "t"}-${i}`}
                        className="rounded-md border border-slate-100 px-2.5 py-1.5 text-[11px] dark:border-slate-800"
                      >
                        <div className={clsx("flex flex-wrap items-center gap-1.5", TABULAR_NUM_CLASS)}>
                          <span className={clsx("chip", TONE_STYLES[meta.tone].badge)}>{meta.label}</span>
                          <span className="font-mono text-slate-500 dark:text-slate-400">
                            {d.at ? formatRelativeShanghai(d.at) : "时间未载明"}
                          </span>
                        </div>
                        {d.detail && (
                          <div className="mt-0.5 flex flex-wrap gap-1.5 font-mono text-[10px] text-slate-500 dark:text-slate-400">
                            {Object.entries(d.detail).map(([k, v]) => (
                              <span key={k} className="chip">
                                {k}：{String(v)}
                              </span>
                            ))}
                          </div>
                        )}
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>
          </div>
        </div>
      </div>

      {/* ---- 编辑备注抽屉 ---- */}
      <SlideDrawer
        open={drawer === "notes"}
        onClose={() => setDrawer(null)}
        title="编辑信源备注"
        subtitle="备注写入治理审计日志，不会改变采集行为"
        footer={
          <div className="flex items-center justify-end gap-1.5">
            <button
              type="button"
              className={clsx("btn", FOCUS_RING)}
              onClick={() => setDrawer(null)}
            >
              取消
            </button>
            <button
              type="button"
              className={clsx("btn btn-primary", FOCUS_RING)}
              disabled={patchMut.isPending}
              onClick={() => patchMut.mutate({ notes: notesDraft })}
            >
              {patchMut.isPending ? "保存中…" : "保存备注"}
            </button>
          </div>
        }
      >
        <label className="label" htmlFor="src-notes">
          备注内容
        </label>
        <textarea
          id="src-notes"
          className={clsx("input mt-1 min-h-[160px] text-xs", FOCUS_RING)}
          value={notesDraft}
          onChange={(e) => setNotesDraft(e.target.value)}
          placeholder="例如：robots 禁止抓取列表页，仅人工查阅官网公告；2026-11 起改用 PDF 公报。"
        />
        <div className="mt-1 text-[11px] text-slate-400">
          当前备注：{src.notes ? cleanSummary(src.notes, 120) : "（空）"}
        </div>
      </SlideDrawer>

      {/* ---- 变更分组抽屉 ---- */}
      <SlideDrawer
        open={drawer === "group"}
        onClose={() => setDrawer(null)}
        title="变更分组与独立性键"
        subtitle="同一主体多渠道 / 镜像 / 联合供稿必须显式归并，否则独立性计数会虚高"
        footer={
          <div className="flex items-center justify-end gap-1.5">
            <button type="button" className={clsx("btn", FOCUS_RING)} onClick={() => setDrawer(null)}>
              取消
            </button>
            <button
              type="button"
              className={clsx("btn btn-primary", FOCUS_RING)}
              disabled={patchMut.isPending || !groupPayload}
              title={groupPayload ? "提交分组变更并写审计" : "请填写变更理由（修改独立性键时后端强制要求）"}
              onClick={() => {
                if (!groupPayload) return;
                patchMut.mutate(groupPayload);
              }}
            >
              {patchMut.isPending ? "保存中…" : "保存分组"}
            </button>
          </div>
        }
      >
        <div className="space-y-2.5">
          <label className="block">
            <span className="label">分组 ID（source_group_id）</span>
            <input
              className={clsx("input mt-1 !py-1 text-xs", FOCUS_RING)}
              value={groupDraft.source_group_id}
              onChange={(e) => setGroupDraft((p) => ({ ...p, source_group_id: e.target.value }))}
              placeholder="grp_xxxxxxxxxxxxxxxx"
            />
          </label>
          <label className="block">
            <span className="label">分组理由</span>
            <select
              className={clsx("input mt-1 !py-1 text-xs", FOCUS_RING)}
              value={groupDraft.group_reason}
              onChange={(e) => setGroupDraft((p) => ({ ...p, group_reason: e.target.value }))}
            >
              <option value="">保持原值</option>
              {Object.entries(GROUP_REASON_META).map(([key, meta]) => (
                <option key={key} value={key}>
                  {meta.label}
                </option>
              ))}
            </select>
          </label>
          <label className="block">
            <span className="label">独立性键（independence_key）</span>
            <input
              className={clsx("input mt-1 !py-1 text-xs", FOCUS_RING)}
              value={groupDraft.independence_key}
              onChange={(e) => setGroupDraft((p) => ({ ...p, independence_key: e.target.value }))}
              placeholder="默认等于 organization_id"
            />
          </label>
          <label className="block">
            <span className="label">变更理由（修改独立性键时必填）</span>
            <textarea
              className={clsx("input mt-1 min-h-[76px] text-xs", FOCUS_RING)}
              value={groupDraft.reason}
              onChange={(e) => setGroupDraft((p) => ({ ...p, reason: e.target.value }))}
              placeholder="例如：与 sec.gov 镜像站同源，归并到同一独立性键以避免弱信号重复计数。"
            />
          </label>
          <div className="rounded-md border border-slate-200 bg-slate-50/80 px-2.5 py-2 text-[11px] leading-relaxed text-slate-600 dark:border-slate-800 dark:bg-slate-950/40 dark:text-slate-300">
            后端会按状态机白名单校验状态变更；非法迁移返回 409
            <span className="font-mono"> INVALID_STATUS_TRANSITION </span>，缺理由返回 422
            <span className="font-mono"> REASON_REQUIRED </span>，失败原因原样展示，不做本地假成功。
          </div>
        </div>
      </SlideDrawer>
    </div>
  );
}
