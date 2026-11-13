import { Globe } from "lucide-react";
import { useT } from "../../i18n";
import type { VisibleBrowserAction, VisibleBrowserStatus } from "../../lib/visibleBrowser";

/**
 * 会话级应用控制条（REQ-99）：位于输入框正上方。
 *
 * - 只渲染当前对话正在运行的会话级应用；没有应用且没有错误时不占空间。
 * - 每个应用一行：状态 + 直接可点的操作按钮（不再需要先打开菜单）。
 * - 归属按钮随状态切换：Agent 持有时显示「我来操作」，人持有时显示「交还 Agent」。
 */
export interface SessionBrowserApp {
  status: VisibleBrowserStatus | null;
  busy: boolean;
  error: string;
  onControl: (action: VisibleBrowserAction) => void;
}

export function SessionAppsBar({ browser }: { browser: SessionBrowserApp }) {
  const t = useT();
  const open = Boolean(browser.status?.open);
  if (!open && !browser.error) return null;
  const human = browser.status?.owner === "human";

  return (
    <div className="mb-2 flex flex-col gap-1.5">
      {open && (
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-primary/20 bg-primary/5 px-2.5 py-1.5">
          <Globe size={13} className="shrink-0 text-primary" />
          <span className="text-2xs font-medium text-on-surface">{t("agent.apps.browser")}</span>
          <span className="text-2xs text-on-surface-variant">
            {human ? t("agent.apps.you_operating") : t("agent.apps.agent_operating")}
          </span>
          <div className="ml-auto flex items-center gap-1.5">
            <button
              type="button"
              disabled={browser.busy}
              onClick={() => browser.onControl(human ? "return" : "takeover")}
              className="rounded-md border border-primary/25 bg-surface px-2 py-1 text-2xs text-primary hover:bg-primary/10 disabled:opacity-50"
            >
              {human ? t("agent.apps.hand_back") : t("agent.apps.take_over")}
            </button>
            <button
              type="button"
              disabled={browser.busy}
              onClick={() => browser.onControl("close")}
              className="rounded-md px-2 py-1 text-2xs text-on-surface-variant hover:bg-surface-container disabled:opacity-50"
            >
              {t("agent.apps.close")}
            </button>
          </div>
        </div>
      )}
      {browser.error && (
        <p role="alert" className="text-2xs text-error">
          {browser.error}
        </p>
      )}
    </div>
  );
}

export default SessionAppsBar;
