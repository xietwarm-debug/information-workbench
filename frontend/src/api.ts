const BASE = "/api/v1";


export class ApiError extends Error {
  status: number;
  code: string;
  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  // 文件上传（FormData）时不得手写 Content-Type，否则浏览器无法补全 multipart boundary。
  const isForm = typeof FormData !== "undefined" && init?.body instanceof FormData;
  const res = await fetch(BASE + path, {
    ...init,
    headers: {
      ...(isForm ? {} : { "Content-Type": "application/json" }),
      ...((init?.headers as Record<string, string> | undefined) ?? {}),
    },
  });
  if (!res.ok) {
    let code = "HTTP_" + res.status;
    let message = res.statusText;
    try {
      const body = await res.json();
      const err = body?.error ?? body?.detail;
      if (typeof err === "string") {
        message = err;
      } else if (err && typeof err === "object") {
        if (err.code) code = err.code;
        if (err.message) message = err.message;
      }
    } catch {
      /* 非 JSON 错误体 */
    }
    throw new ApiError(res.status, code, message);
  }
  return (await res.json()) as T;
}

const qs = (params: Record<string, unknown>) => {
  const p = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== "" && !(Array.isArray(v) && v.length === 0)) {
      p.set(k, String(v));
    }
  });
  const s = p.toString();
  return s ? `?${s}` : "";
};

export const api = {
  /** 今日情报（首页准入）：top_changes / pending / watchlist / personal / domains / stats */
  home: (day?: string) => req<any>(`/home${qs({ day })}`),
  qualityDistribution: (days = 7) => req<any>(`/quality/distribution${qs({ days })}`),
  dashboard: () => req<any>("/dashboard"),
  articles: (params: Record<string, unknown>) => req<any>(`/articles${qs(params)}`),
  article: (id: number) => req<any>(`/articles/${id}`),
  search: (q: string, extra: Record<string, unknown> = {}) => req<any>(`/search${qs({ q, ...extra })}`),
  setState: (id: number, patch: Record<string, unknown>) =>
    req<any>(`/articles/${id}/state`, { method: "PATCH", body: JSON.stringify(patch) }),
  publishers: (params: Record<string, unknown>) => req<any>(`/publishers${qs(params)}`),
  publisher: (id: string) => req<any>(`/publishers/${id}`),
  channels: (params: Record<string, unknown>) => req<any>(`/channels${qs(params)}`),
  endpoints: (params: Record<string, unknown>) => req<any>(`/endpoints${qs(params)}`),
  facets: () => req<any>("/sources/facets"),
  subscriptions: () => req<any>("/subscriptions"),
  createSubscription: (payload: Record<string, unknown>) =>
    req<any>("/subscriptions", { method: "POST", body: JSON.stringify(payload) }),
  updateSubscription: (id: number, patch: Record<string, unknown>) =>
    req<any>(`/subscriptions/${id}`, { method: "PATCH", body: JSON.stringify(patch) }),
  deleteSubscription: (id: number) =>
    req<any>(`/subscriptions/${id}`, { method: "DELETE" }),
  collectSubscription: (id: number) =>
    req<any>(`/subscriptions/${id}/collect`, { method: "POST" }),
  collectEndpoint: (epId: string) =>
    req<any>(`/endpoints/${epId}/collect`, { method: "POST" }),
  collectDueSources: () =>
    req<{ budget_limited: boolean; results: {
      source_id: string; name: string; ok?: boolean; skipped?: boolean | string;
      items?: number; new_articles?: number; duplicates?: number; error_type?: string;
      ingest_error?: string; reason_code?: string; first_new_article_id?: number;
    }[] }>("/registry/collect-due", { method: "POST" }),
  collectionStatus: () => req<any>("/collections/status"),
  jobs: (params: Record<string, unknown>) => req<any>(`/jobs${qs(params)}`),
  topics: () => req<any>("/topics"),
  createTopic: (payload: Record<string, unknown>) =>
    req<any>("/topics", { method: "POST", body: JSON.stringify(payload) }),
  updateTopic: (id: number, patch: Record<string, unknown>) =>
    req<any>(`/topics/${id}`, { method: "PATCH", body: JSON.stringify(patch) }),
  deleteTopic: (id: number) => req<any>(`/topics/${id}`, { method: "DELETE" }),
  runTopics: (id?: number) =>
    req<any>(`/topics/run${id ? `?topic_id=${id}` : ""}`, { method: "POST" }),
  topicArticles: (id: number, params: Record<string, unknown> = {}) =>
    req<any>(`/topics/${id}/articles${qs(params)}`),
  briefs: (limit = 30) => req<any>(`/briefs${qs({ limit })}`),
  brief: (day: string) => req<any>(`/briefs/${day}`),
  generateBrief: (day?: string, opts: { window_hours?: number; ai?: boolean } = {}) =>
    req<any>(`/briefs/generate${qs({ day, window_hours: opts.window_hours ?? 24, ai: opts.ai ?? true })}`,
      { method: "POST" }),
  exportBrief: (day: string) =>
    req<any>(`/briefs/${day}/export`, { method: "POST" }),
  collections: (params: Record<string, unknown>) => req<any>(`/collections${qs(params)}`),
  notes: () => req<any>("/notes"),
  note: (articleId: number) => req<any>(`/notes/${articleId}`),
  saveNote: (articleId: number, content: string) =>
    req<any>("/notes", { method: "POST", body: JSON.stringify({ article_id: articleId, content }) }),
  exportArticle: (payload: Record<string, unknown>) =>
    req<any>("/exports/articles", { method: "POST", body: JSON.stringify(payload) }),
  exportPreview: (id: number) => req<any>(`/exports/preview/${id}`),
  analysisRun: (payload: Record<string, unknown>) =>
    req<any>("/analysis/run", { method: "POST", body: JSON.stringify(payload) }),
  analysisUsage: () => req<any>("/analysis/usage"),
  analysisQueue: () => req<any>("/analysis/queue"),
  analysisStatus: () => req<any>("/analysis/status"),
  // ---- v0.3 事件
  eventsMeta: () => req<any>("/events/meta"),
  events: (q: Record<string, unknown> = {}) => req<any>("/events" + qs(q)),
  eventsStats: () => req<any>("/events/stats"),
  eventDashboard: () => req<any>("/events/dashboard"),
  event: (id: string, markRead = false) => req<any>(`/events/${id}?mark_read=${markRead}`),
  eventGaps: (id: string) => req<any>(`/events/${id}/gaps`),
  eventPatch: (id: string, payload: Record<string, unknown>) =>
    req<any>(`/events/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  eventMerge: (id: string, sourceIds: string[], reason = "用户手动合并") =>
    req<any>(`/events/${id}/merge`, { method: "POST", body: JSON.stringify({ source_ids: sourceIds, reason }) }),
  eventSplit: (id: string, articleIds: number[], newTitle?: string) =>
    req<any>(`/events/${id}/split`, { method: "POST", body: JSON.stringify({ article_ids: articleIds, new_title: newTitle }) }),
  eventRemoveArticle: (id: string, articleId: number, reason = "用户移除错误关联") =>
    req<any>(`/events/${id}/articles/remove`, { method: "POST", body: JSON.stringify({ article_id: articleId, reason }) }),
  eventAddArticle: (id: string, articleId: number, reason = "用户补充遗漏文章") =>
    req<any>(`/events/${id}/articles/add`, { method: "POST", body: JSON.stringify({ article_id: articleId, reason }) }),
  eventUndo: (id: string) => req<any>(`/events/${id}/undo`, { method: "POST" }),
  eventWatch: (id: string, notifyLevel = "MATERIAL", following = true) =>
    req<any>(`/events/${id}/watch`, { method: "POST", body: JSON.stringify({ notify_level: notifyLevel, following }) }),
  eventStar: (id: string, starred = true) =>
    req<any>(`/events/${id}/star`, { method: "POST", body: JSON.stringify({ starred }) }),
  eventNote: (id: string, note: string | null, tags?: string[]) =>
    req<any>(`/events/${id}/note`, { method: "POST", body: JSON.stringify({ note, tags }) }),
  eventCluster: (payload: Record<string, unknown>) =>
    req<any>("/events/cluster", { method: "POST", body: JSON.stringify(payload) }),
  eventClaims: (id: string) => req<any>(`/events/${id}/claims`, { method: "POST" }),
  eventDigest: (id: string) => req<any>(`/events/${id}/digest`, { method: "POST" }),
  eventBrief: (payload: Record<string, unknown>) =>
    req<any>("/events/brief/build", { method: "POST", body: JSON.stringify(payload) }),
  eventExport: (payload: Record<string, unknown>) =>
    req<any>("/events/export", { method: "POST", body: JSON.stringify(payload) }),
  eventExportOne: (id: string) => req<any>(`/events/${id}/export`, { method: "POST" }),
  eventUnread: (hours = 168) => req<any>(`/events/unread?hours=${hours}`),
  eventReviewQueue: () => req<any>("/events/review-queue"),
  eventSystemHealth: () => req<any>("/events/system/health"),
  eventPause: (minutes = 30, reason = "手动暂停") =>
    req<any>("/events/system/pause", { method: "POST", body: JSON.stringify({ minutes, reason }) }),
  eventResume: () => req<any>("/events/system/resume", { method: "POST" }),
  health: () => req<any>("/health"),
  settings: () => req<any>("/settings"),
  saveSettings: (payload: Record<string, unknown>) =>
    req<any>("/settings", { method: "PUT", body: JSON.stringify(payload) }),
  backup: () => req<any>("/backup", { method: "POST" }),
  backups: () => req<any>("/backups"),
  stats: () => req<any>("/stats"),
  // ---- v0.4 主动研究
  researchOverview: () => req<any>("/research/overview"),
  researchTasks: (params: Record<string, unknown> = {}) =>
    req<any>(`/research/tasks${qs(params)}`),
  researchTask: (id: string) => req<any>(`/research/tasks/${id}`),
  createResearchTask: (payload: Record<string, unknown>) =>
    req<any>("/research/tasks", { method: "POST", body: JSON.stringify(payload) }),
  runResearchTask: (id: string, maxRounds: number | null = null, doFetch = true) =>
    req<any>(`/research/tasks/${id}/run`,
      { method: "POST", body: JSON.stringify({ max_rounds: maxRounds, do_fetch: doFetch }) }),
  pauseResearchTask: (id: string) =>
    req<any>(`/research/tasks/${id}/pause`, { method: "POST" }),
  resumeResearchTask: (id: string) =>
    req<any>(`/research/tasks/${id}/resume`, { method: "POST" }),
  cancelResearchTask: (id: string) =>
    req<any>(`/research/tasks/${id}/cancel`, { method: "POST" }),
  savedReports: (page: number) => req<{ items: SavedReport[]; total: number }>(`/research/reports${qs({ page })}`),
  savedReport: (id: string) => req<SavedReport & { markdown: string | null; review_note?: string }>(`/research/reports/${encodeURIComponent(id)}`),
  researchTaskReport: (id: string) =>
    req<any>(`/research/tasks/${id}/report`, { method: "POST" }),
  exportResearchReport: (reportId: string) =>
    req<any>(`/research/reports/${reportId}/export`, { method: "POST" }),
  discoverResearchSources: (id: string) =>
    req<any>(`/research/tasks/${id}/discover-sources`, { method: "POST" }),
  researchGaps: (params: Record<string, unknown> = {}) =>
    req<any>(`/research/gaps${qs(params)}`),
  analyzeEventGaps: (eventId: string) =>
    req<any>(`/research/events/${eventId}/gaps/analyze`, { method: "POST" }),
  setGapStatus: (gapId: string, status: string, note?: string) =>
    req<any>(`/research/gaps/${gapId}/status`,
      { method: "POST", body: JSON.stringify({ status, note }) }),
  sourceCandidates: (params: Record<string, unknown> = {}) =>
    req<any>(`/research/sources/candidates${qs(params)}`),
  verifySourceCandidate: (cid: string) =>
    req<any>(`/research/sources/candidates/${cid}/verify`, { method: "POST" }),
  approveSourceCandidate: (cid: string) =>
    req<any>(`/research/sources/candidates/${cid}/approve`, { method: "POST" }),
  rejectSourceCandidate: (cid: string, reason = "用户拒绝") =>
    req<any>(`/research/sources/candidates/${cid}/reject${qs({ reason })}`,
      { method: "POST" }),
  researchUsage: (days = 7) => req<any>(`/research/usage${qs({ days })}`),
  researchStats: () => req<any>("/research/stats"),
  researchProviders: () => req<any>("/research/providers"),
  probeProviders: () => req<any>("/research/providers/probe", { method: "POST" }),
  // ---- v0.5 弱信号与机会发现实验室
  getSignals: (params: Record<string, unknown> = {}) =>
    req<any>(`/signals${qs(params)}`),
  getSignalDetail: (id: string) =>
    req<any>(`/signals/${encodeURIComponent(id)}`),
  scanSignals: (payload: Record<string, unknown> = {}) =>
    req<any>("/signals/scan", { method: "POST", body: JSON.stringify(payload) }),
  verifySignalCounterEvidence: (id: string, payload: Record<string, unknown> = {}) =>
    req<any>(`/signals/${encodeURIComponent(id)}/verify-counter`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  createOpportunityHypothesis: (id: string, payload: Record<string, unknown> = {}) =>
    req<any>(`/signals/${encodeURIComponent(id)}/hypothesis`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  patchSignal: (id: string, payload: Record<string, unknown>) =>
    req<any>(`/signals/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  launchSignalResearch: (id: string, payload: Record<string, unknown> = {}) =>
    req<any>(`/signals/${encodeURIComponent(id)}/research`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  exportSignalObsidian: (id: string) =>
    req<any>(`/signals/${encodeURIComponent(id)}/export`, { method: "POST" }),
  // ---- v0.6 信息源注册中心（/api/v1/registry/*）
  registrySources: (params: Record<string, unknown> = {}) =>
    req<any>(`/registry/sources${qs(params)}`),
  registrySource: (sourceId: string) =>
    req<any>(`/registry/sources/${encodeURIComponent(sourceId)}`),
  registryPatchSource: (sourceId: string, payload: Record<string, unknown>) =>
    req<any>(`/registry/sources/${encodeURIComponent(sourceId)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  registryProbe: (sourceId: string) =>
    req<any>(`/registry/sources/${encodeURIComponent(sourceId)}/probe`, { method: "POST" }),
  registryProbeBatch: (payload: Record<string, unknown>) =>
    req<any>("/registry/probe-batch", { method: "POST", body: JSON.stringify(payload) }),
  registryProbes: (sourceId: string, limit = 20) =>
    req<any>(`/registry/sources/${encodeURIComponent(sourceId)}/probes${qs({ limit })}`),
  registryHealth: () => req<any>("/registry/health/overview"),
  registryDrift: (params: Record<string, unknown> = {}) =>
    req<any>(`/registry/health/drift${qs(params)}`),
  registryOrganizations: (params: Record<string, unknown> = {}) =>
    req<any>(`/registry/organizations${qs(params)}`),
  registryImportDryRun: (payload: Record<string, unknown>) =>
    req<any>("/registry/import/dry-run", { method: "POST", body: JSON.stringify(payload) }),
  /** 直接上传 .json/.csv 文件（multipart/form-data，字段名 file） */
  registryImportDryRunFile: (file: File, mode: "merge" | "replace" = "merge") => {
    const form = new FormData();
    form.append("file", file);
    form.append("mode", mode);
    return req<any>(`/registry/import/dry-run${qs({ mode })}`, { method: "POST", body: form });
  },
  registryImportCommit: (batchId: number | string) =>
    req<any>(`/registry/import/${encodeURIComponent(String(batchId))}/commit`, {
      method: "POST",
    }),
  registryImportBatches: (limit = 20) =>
    req<any>(`/registry/import/batches${qs({ limit })}`),
  registryReviewQueue: (params: Record<string, unknown> = {}) =>
    req<any>(`/registry/review${qs(params)}`),
  registryReviewMark: (itemId: number | string, payload: Record<string, unknown>) =>
    req<any>(`/registry/review/${encodeURIComponent(String(itemId))}`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  registryReviewSummary: () => req<any>("/registry/review/summary"),
};

export type SavedReport = {report_id: string; task_id: string; title: string; created_at: string; review_status: string | null; taxonomy_version: string | null};
