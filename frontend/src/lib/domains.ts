/**
 * domains.ts —— 领域（主题）菜单的数据来源修正（v0.6.2 UI-01 前端侧）
 *
 * 背景：领域菜单曾直接用 `/sources/facets` 的 `Publisher.domain`，那是**机构站点域名**
 * （carbonbrief.org / www.gov.uk），不是研究领域。修复原则：
 *   1. 领域菜单只用**受控领域词表**（来自文章主域分布 `by_primary_domain` 的枚举）；
 *   2. 历史遗留的“主机名当领域”一律不发进菜单，兜底归入「未分类」；
 *   3. 「未分类」始终保留，可筛到主域为空/被污染的条目。
 *
 * 该模块只做展示层归一，不改后端数据。
 */
import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api";
import { Facet } from "../types";

/** 「未分类」在选择器里的哨兵值（不会发给后端，由前端做主机名兜底过滤） */
export const UNKNOWN_DOMAIN = "__UNKNOWN__";
export const UNKNOWN_DOMAIN_LABEL = "未分类";

/** 常见顶级域（含国家二级域），用于识别“主机形式”的领域值 */
const TLD_ALT = [
  "com", "org", "net", "gov", "edu", "mil", "int", "info", "biz", "name", "pro",
  "io", "ai", "co", "cn", "uk", "jp", "de", "fr", "ru", "in", "hk", "tw", "sg",
  "kr", "eu", "us", "ca", "au", "ch", "nl", "se", "no", "fi", "dk", "pl", "es",
  "it", "br", "mx", "za", "tr", "ae", "me", "tv", "cc", "dev", "app", "xyz",
  "top", "site", "news", "tech", "online", "club", "live", "world", "press",
  "gov\\.uk", "co\\.uk", "org\\.uk", "ac\\.uk", "gov\\.cn", "com\\.cn", "edu\\.cn",
  "org\\.cn", "net\\.cn", "gov\\.hk", "com\\.hk", "gov\\.tw", "com\\.tw",
  "gov\\.au", "com\\.au", "co\\.jp", "go\\.jp", "ac\\.jp", "or\\.jp", "co\\.nz",
  "gov\\.sg", "com\\.sg", "com\\.br", "gov\\.br", "gc\\.ca", "gov\\.in", "co\\.in",
];

const HOST_RE = new RegExp(`^(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\\.)+(?:${TLD_ALT.join("|")})$`, "i");

/** 去掉协议、路径、端口、尾部点，得到纯主机候选 */
export function hostCandidate(value?: string | null): string {
  let v = (value ?? "").trim().toLowerCase();
  if (!v) return "";
  v = v.replace(/^[a-z]+:\/\//, "");
  v = v.split("/")[0].split("?")[0].split("#")[0];
  v = v.split("@").pop() ?? v;
  v = v.replace(/:\d+$/, "");
  v = v.replace(/\.+$/, "");
  return v;
}

/** 是否是“主机名形态”的值（carbonbrief.org / www.gov.uk / microsoft.com:443/path） */
export function looksLikeHostname(value?: string | null): boolean {
  const raw = (value ?? "").trim();
  if (!raw) return false;
  if (/^[a-z]+:\/\//i.test(raw)) return true;
  const host = hostCandidate(raw);
  if (!host) return false;
  if (/^www\./i.test(host)) return true;
  return HOST_RE.test(host);
}

/** 该领域值是否应归入「未分类」 */
export function isUnknownDomain(value?: string | null): boolean {
  const v = (value ?? "").trim();
  if (!v) return true;
  if (v === "(NULL)" || v === "NULL" || v === "null") return true;
  if (v === UNKNOWN_DOMAIN || v === "UNKNOWN" || v === "未分类" || v === "未知") return true;
  return looksLikeHostname(v);
}

export interface ControlledDomains {
  /** 受控领域（已剔除主机名），按条数降序 */
  items: Facet[];
  /** 「未分类」的条数（主域为空 + 历史主机名污染） */
  unknownCount: number;
  /** 被兜底过滤掉的主机名取值，供诊断展示 */
  hostValues: string[];
  /** 全部条数 */
  totalCount: number;
}

export const EMPTY_CONTROLLED_DOMAINS: ControlledDomains = {
  items: [],
  unknownCount: 0,
  hostValues: [],
  totalCount: 0,
};

/** 把 `{领域: 条数}` 分布归一为受控领域菜单（主机名一律折叠进「未分类」） */
export function buildControlledDomains(byDomain?: Record<string, number> | null): ControlledDomains {
  if (!byDomain) return EMPTY_CONTROLLED_DOMAINS;
  const items: Facet[] = [];
  const hostValues: string[] = [];
  let unknownCount = 0;
  let totalCount = 0;
  for (const [rawValue, rawCount] of Object.entries(byDomain)) {
    const count = Number(rawCount) || 0;
    totalCount += count;
    if (isUnknownDomain(rawValue)) {
      unknownCount += count;
      if (looksLikeHostname(rawValue)) hostValues.push(rawValue);
      continue;
    }
    items.push({ value: rawValue, count });
  }
  items.sort((a, b) => b.count - a.count || a.value.localeCompare(b.value));
  hostValues.sort();
  return { items, unknownCount, hostValues, totalCount };
}

/**
 * 领域菜单数据源：文章主域分布（受控词表），而不是机构站点域名。
 * 5 分钟缓存；后端若新增专用领域枚举接口，只需替换 queryFn。
 */
export function useControlledDomains() {
  const q = useQuery({
    queryKey: ["domain-vocab", "articles"],
    queryFn: () => api.qualityDistribution(3650),
    staleTime: 600_000,
  });
  return useMemo(
    () => ({ ...buildControlledDomains(q.data?.by_primary_domain), isLoading: q.isLoading, error: q.error }),
    [q.data, q.isLoading, q.error],
  );
}
