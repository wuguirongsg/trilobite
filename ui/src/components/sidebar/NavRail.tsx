import { Bot, Clock, GitBranch, Globe, LayoutGrid, PenLine, Rows3 } from "lucide-react";
import { useState } from "react";
import { browserClient } from "../browser/browserClient";
import { useT, type I18nKey } from "../../i18n";
import { useUiStore, type AppView } from "../../stores/uiStore";
import { NAV_RAIL_WIDTH } from "./sidebarLayout";
import { ProjectSwitcher } from "./ProjectSwitcher";

/**
 * 常驻图标栏（REQ-72，Codex 式布局）。
 *
 * 只承载入口与状态：纯图标 + 悬浮提示 + 选中态；底部放分支入口与项目切换器。
 * 侧栏面板显示什么由 `sidebarPanelContent(view)` 决定，本组件不关心。
 */
const RAIL_ITEMS: {
  id: AppView;
  labelKey: I18nKey;
  icon: React.ElementType;
  iconColor: string;
}[] = [
  { id: "agent", labelKey: "nav.agent", icon: Bot, iconColor: "text-purple-400" },
  { id: "gallery", labelKey: "nav.gallery", icon: LayoutGrid, iconColor: "text-secondary" },
  { id: "projects", labelKey: "nav.projects", icon: Rows3, iconColor: "text-tertiary" },
  { id: "workspace", labelKey: "nav.workspace", icon: PenLine, iconColor: "text-primary" },
  { id: "git", labelKey: "nav.git", icon: Clock, iconColor: "text-primary" },
];

export function NavRail({ pendingCount }: { pendingCount: number }) {
  const [browserError, setBrowserError] = useState("");
  const t = useT();
  const { view, setView, gitStatus } = useUiStore();
  const branchLabel = `trilobite · ${gitStatus?.branch ?? "main"}`;

  return (
    <div
      className="nav-rail flex h-full flex-shrink-0 flex-col justify-between border-r border-outline-variant bg-surface-container"
      style={{ width: NAV_RAIL_WIDTH }}
    >
      <nav className="flex flex-col items-center gap-2.5 py-3" aria-label={t("nav.workspace")}>
        {RAIL_ITEMS.map(({ id, labelKey, icon: Icon, iconColor }) => {
          const isActive = view === id;
          const showPendingDot = id === "git" && pendingCount > 0;
          return (
            <button
              key={id}
              type="button"
              onClick={() => void setView(id)}
              title={t(labelKey)}
              aria-label={t(labelKey)}
              aria-current={isActive ? "page" : undefined}
              className={`relative flex h-10 w-10 items-center justify-center rounded-lg transition-colors ${
                isActive
                  ? "bg-surface-container-lowest dark:bg-surface-container-high shadow-sm"
                  : "hover:bg-surface-container-lowest dark:hover:bg-surface-container-high"
              }`}
            >
              <Icon
                size={18}
                className={
                  isActive
                    ? "text-primary drop-shadow-[0_0_5px_rgba(0,255,157,0.45)]"
                    : iconColor + " opacity-80"
                }
              />
              {showPendingDot && (
                <span className="absolute right-1.5 top-1.5 h-1.5 w-1.5 rounded-full bg-primary" />
              )}
            </button>
          );
        })}
        <button type="button" title="浏览器（手动原型）" aria-label="打开浏览器工作区"
          className="flex h-10 w-10 items-center justify-center rounded-lg text-on-surface-variant hover:bg-surface-container-high"
          onClick={() => { setBrowserError(""); void browserClient.open().catch((reason) => setBrowserError(String(reason))); }}>
          <Globe size={18} />
        </button>
        {browserError && <p role="alert" className="absolute left-14 top-12 z-50 max-w-sm rounded-lg bg-surface-container-high p-3 text-sm text-on-surface shadow-md">{browserError}</p>}
      </nav>

      <div className="flex flex-col items-center gap-2.5 pb-3 pt-1">
        <button
          type="button"
          onClick={() => void setView("git")}
          title={t("sidebar.footer_branch", { branch: branchLabel })}
          aria-label={t("sidebar.footer_branch", { branch: branchLabel })}
          className="flex h-10 w-10 items-center justify-center rounded-lg text-on-surface-variant transition-colors hover:bg-surface-container-lowest hover:text-on-surface dark:hover:bg-surface-container-high"
        >
          <GitBranch size={18} />
        </button>
        <ProjectSwitcher placement="up" compact />
      </div>
    </div>
  );
}
