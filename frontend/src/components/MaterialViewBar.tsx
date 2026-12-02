/**
 * MaterialViewBar.tsx —— 「可读一手材料」默认视图开关（v0.6.2）
 *
 * 只是把已有的列表过滤能力标准化成一个开关；不新增徽章体系、不引入动画。
 * 隐藏的条目仍留在后端数据里，点击「显示全部材料」即完整恢复。
 */
import clsx from "clsx";
import { TABULAR_NUM_CLASS } from "../lib/format";
import { describeHidden, HideReason, MATERIAL_VIEWS, MaterialView } from "../lib/materialView";

export function MaterialViewBar({
  total,
  hiddenCount,
  counts,
  showAll,
  onChange,
  compact,
  className,
  view,
  onViewChange,
}: {
  total: number;
  hiddenCount: number;
  counts: Record<HideReason, number>;
  showAll: boolean;
  onChange: (next: boolean) => void;
  compact?: boolean;
  className?: string;
  view?: MaterialView;
  onViewChange?: (view: MaterialView) => void;
}) {
  const detail = describeHidden(counts);
  return (
    <div
      data-testid="material-view-bar"
      className={clsx(
        "flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500 dark:text-slate-400",
        className,
      )}
    >
      <span className="flex flex-wrap items-center gap-1.5">
        <span className="font-medium text-slate-600 dark:text-slate-300">
          材料视图：{view ? MATERIAL_VIEWS[view] : showAll ? "全部材料" : "可读一手材料"}
        </span>
        <span className={clsx("font-mono text-slate-400", TABULAR_NUM_CLASS)}>
          <span data-testid="material-visible-count">{Math.max(total - hiddenCount, 0)}</span>
          {" / "}
          <span data-testid="material-total-count">{total}</span>
        </span>
        {!showAll && hiddenCount > 0 && (
          <span data-testid="material-hidden-count" className="text-slate-400">
            已隐藏 {hiddenCount} 条（{detail}）
          </span>
        )}
        {!showAll && hiddenCount === 0 && (
          <span data-testid="material-hidden-count" className="text-slate-400">
            当前列表无可隐藏条目
          </span>
        )}
      </span>
      {onViewChange ? <div className="flex flex-wrap gap-2">{(Object.keys(MATERIAL_VIEWS) as MaterialView[]).map((value) => <button type="button" key={value} aria-pressed={view === value} className="btn !py-0.5 !px-2" onClick={() => onViewChange(value)}>{MATERIAL_VIEWS[value]}</button>)}</div> : <label
        className={clsx(
          "inline-flex cursor-pointer items-center gap-1.5 rounded border border-slate-200 px-1.5 py-0.5 dark:border-slate-700",
          compact && "text-[10px]",
        )}
        title="默认隐藏预定未来、无正文与纯索引条目；开关后恢复后端返回的全部材料（不删除任何数据）"
      >
        <input
          data-testid="material-view-toggle"
          type="checkbox"
          checked={showAll}
          onChange={(e) => onChange(e.target.checked)}
        />
        <span>显示全部材料</span>
      </label>}
    </div>
  );
}
