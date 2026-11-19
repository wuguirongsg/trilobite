import type { ReactNode } from "react";

/**
 * 设置子页统一排版骨架。
 *
 * 之前每个 Tab 各自写外框，出现了三类漂移：
 * 1. 宽度：有的自带 `max-w-3xl mx-auto`、有的铺满，内容列左右边不一致；
 * 2. 标题：`text-xl` / `text-lg` / `text-sm` / `font-bold` 混用，还有页面干脆没有标题；
 * 3. 节奏：根节点 `space-y-4/5/6` 与 `gap-4` 混用。
 *
 * 统一后：内容列宽度由 SettingsPage 的容器决定，这里只保证「一栏、同一纵向节奏」；
 * 页头字号、副标题颜色、动作按钮位置集中一处，新增 Tab 直接复用即可。
 */

/** Tab 根节点：宽度交给父容器，纵向节奏固定 space-y-6。 */
export function SettingsTabShell({
  children,
  className = "",
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <div className={`settings-tab w-full space-y-6 text-on-surface ${className}`.trim()}>
      {children}
    </div>
  );
}

/** 页头动作按钮（刷新、重试等次要操作）统一外观。 */
export const settingsHeaderActionClass =
  "flex shrink-0 items-center gap-1.5 rounded-lg border border-outline-variant/30 px-2.5 py-1.5 text-xs text-on-surface-variant transition-colors hover:bg-surface-container-high disabled:opacity-40";

/**
 * Tab 页头：标题（text-lg）+ 说明（text-xs）+ 右侧动作区。
 * 标题当作整页的一级标题，页面内的分块标题用 text-sm font-semibold。
 */
export function SettingsTabHeader({
  title,
  description,
  actions,
}: {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <header className="flex flex-wrap items-start justify-between gap-4">
      <div className="min-w-0">
        <h2 className="text-lg font-semibold tracking-tight text-on-surface">{title}</h2>
        {description ? (
          <p className="mt-1 max-w-2xl text-xs leading-relaxed text-on-surface-variant/60">
            {description}
          </p>
        ) : null}
      </div>
      {actions ? (
        <div className="flex shrink-0 flex-wrap items-center gap-1.5">{actions}</div>
      ) : null}
    </header>
  );
}
