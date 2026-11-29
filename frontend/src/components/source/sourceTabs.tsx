/**
 * frontend/src/components/source/sourceTabs.tsx
 *
 * v0.6 信息源注册中心族（注册中心 / 批量导入 / 健康总览 / 人工复核）共享的二级导航条。
 *
 * 设计约束（见 research/v0.6/source_engineering/_notes/architecture_frontend_v06.md §2.2）：
 * - 不新增侧栏条目（`NAV_GROUPS` 保持不变），二级切换由一个 `SegmentedTabs` 承载，
 *   与既有 /sources 与 /sources/candidates 的双 Tab 范式同构，扩展为 5 个 Tab；
 * - 五个页面各自渲染同一条导航，保证切换路径唯一且可回退；
 * - 不引入任何 UI 库，颜色一律取自 `TONE_STYLES`。
 */

import { useNavigate } from "react-router-dom";
import { SegmentedTabs } from "../UIPrimitives";
import type { SemanticTone } from "../../lib/labels";
import { ApiError } from "../../api";

/**
 * 统一键盘焦点环：`.btn` / `.input` 之外的自定义交互元素（表格行、文件选择区、卡片按钮）
 * 必须显式挂载，保证 1366×768 下键盘操作焦点始终可见。
 */
export const FOCUS_RING =
  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500/60 focus-visible:ring-offset-1 dark:focus-visible:ring-offset-slate-900";

export type SourceTabKey = "library" | "registry" | "import" | "health" | "review";

export interface SourceTabDef {
  key: SourceTabKey;
  label: string;
  to: string;
  tone?: SemanticTone;
  hint: string;
}

/** 五页共享的二级导航定义（顺序即视觉顺序） */
export const SOURCE_TABS: SourceTabDef[] = [
  {
    key: "library",
    label: "正式权威信源库",
    to: "/sources",
    hint: "机构 → 渠道 → 入口三级目录，默认仅订阅精选可用入口",
  },
  {
    key: "registry",
    label: "注册中心",
    to: "/sources/registry",
    tone: "emerald",
    hint: "六层身份与治理状态的唯一权威台账 · 支持批量探测",
  },
  {
    key: "import",
    label: "批量导入",
    to: "/sources/import",
    tone: "indigo",
    hint: "先 dry-run 全量校验，零错误后才允许提交入库",
  },
  {
    key: "health",
    label: "健康总览",
    to: "/sources/health",
    tone: "amber",
    hint: "健康 / 降级 / 暂停 / 失效四态聚合与开放漂移事件",
  },
  {
    key: "review",
    label: "人工复核",
    to: "/sources/review",
    tone: "violet",
    hint: "校验问题与治理疑点的人工裁决队列",
  },
];

export interface SourceTabBarProps {
  value: SourceTabKey;
  /** 可选计数（如注册中心总数、待复核条数），来自真实接口而非估算 */
  counts?: Partial<Record<SourceTabKey, number | string | null>>;
}

export function SourceTabBar({ value, counts }: SourceTabBarProps) {
  const nav = useNavigate();
  const current = SOURCE_TABS.find((t) => t.key === value);

  return (
    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-white px-4 py-2 dark:border-slate-800 dark:bg-slate-900">
      <SegmentedTabs<SourceTabKey>
        size="sm"
        value={value}
        onChange={(key) => {
          if (key === value) return;
          const target = SOURCE_TABS.find((t) => t.key === key);
          if (target) nav(target.to);
        }}
        items={SOURCE_TABS.map((t) => ({
          key: t.key,
          label: t.label,
          tone: t.tone,
          count: counts?.[t.key] ?? undefined,
          tooltip: t.hint,
        }))}
      />
      <span className="text-[11px] text-slate-400 dark:text-slate-500">{current?.hint}</span>
    </div>
  );
}

export interface RegistryErrorState {
  /** 后端 settings.registry.enabled=false → 503 REGISTRY_DISABLED */
  disabled: boolean;
  /** 404：当前记录或路由在注册中心不存在 */
  notFound: boolean;
  title: string;
  hint: string;
}

/**
 * 统一的注册中心错误判读：区分「服务未启用（503）」/「记录不存在（404）」/「其他异常」，
 * 保证页面在真实后端未启动或未启用时给出诚实诊断，而不是空白或假数据。
 */
export function registryErrorState(error: unknown, subject = "注册中心"): RegistryErrorState {
  const isApi = error instanceof ApiError;
  const status = isApi ? error.status : undefined;
  const code = isApi ? error.code : undefined;

  if (code === "REGISTRY_DISABLED" || status === 503) {
    return {
      disabled: true,
      notFound: false,
      title: "信息源注册中心当前未启用",
      hint: "后端返回 503 / REGISTRY_DISABLED：需在系统设置中开启 settings.registry.enabled 后重试。本页不会展示任何虚构数据。",
    };
  }
  if (code === "SOURCE_NOT_FOUND" || status === 404) {
    return {
      disabled: false,
      notFound: true,
      title: `${subject}暂不可用（HTTP 404）`,
      hint: "后端未提供该注册中心接口，或该记录不存在：请确认后端版本已包含 v0.6 注册中心路由（探测执行与健康聚合可能由独立模块提供），并核对源标识拼写。本页不会展示任何虚构数据。",
    };
  }
  return {
    disabled: false,
    notFound: false,
    title: `${subject}数据未能载入`,
    hint: "请确认本地后端服务（默认 127.0.0.1:8077）处于运行态，随后点击重新加载。",
  };
}
