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
  const res = await fetch(BASE + path, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!res.ok) {
    let code = "HTTP_" + res.status;
    let message = res.statusText;
    try {
      const body = await res.json();
      const err = body?.error ?? body?.detail;
      if (err?.code) code = err.code;
      if (err?.message) message = err.message;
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
  collectRun: (payload: Record<string, unknown>) =>
    req<any>("/collections/run", { method: "POST", body: JSON.stringify(payload) }),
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
  health: () => req<any>("/health"),
  settings: () => req<any>("/settings"),
  saveSettings: (payload: Record<string, unknown>) =>
    req<any>("/settings", { method: "PUT", body: JSON.stringify(payload) }),
  backup: () => req<any>("/backup", { method: "POST" }),
  backups: () => req<any>("/backups"),
  stats: () => req<any>("/stats"),
};
