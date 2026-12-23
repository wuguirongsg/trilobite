import { AgentMascotIcon } from "../AgentMascotIcon";
import {
  CalendarClock,
  FolderKanban,
  GitBranch,
  LayoutGrid,
  Rows3,
  Settings,
  SquareTerminal,
} from "lucide-react";
import { useState } from "react";
import { openTerminalWorkspace } from "../../lib/terminalWorkspace";
import { useT, type I18nKey } from "../../i18n";
import { useUiStore, type AppView } from "../../stores/uiStore";
import { NAV_RAIL_WIDTH } from "./sidebarLayout";

/**
 * 常驻图标栏（REQ-72，Codex 式布局）。
 *
 * 只承载入口与状态：纯图标 + 悬浮提示 + 选中态；底部放 Git 与设置入口。
 * 侧栏面板显示什么由 `sidebarPanelContent(view)` 决定，本组件不关心。
 */
const RAIL_ITEMS: {
  id: AppView;
  labelKey: I18nKey;
  icon: React.ElementType;
  /** 划过时恢复的模块色。写成完整静态类名，Tailwind 的 JIT 才扫得到；
   *  这里不承载「常驻配色」，未划过时一律深灰。 */
  hoverColorClass: string;
}[] = [
  { id: "agent", labelKey: "nav.agent", icon: AgentMascotIcon, hoverColorClass: "group-hover:text-[#3fa905]" },
  {
    id: "gallery",
    labelKey: "nav.gallery",
    icon: LayoutGrid,
    hoverColorClass: "group-hover:text-secondary",
  },
  {
    id: "projects",
    labelKey: "nav.projects",
    icon: Rows3,
    hoverColorClass: "group-hover:text-tertiary",
  },
  {
    // REQ-325：日程从设置页搬出来，与工作区/项目同级的常驻入口。
    id: "schedule",
    labelKey: "nav.schedule",
    icon: CalendarClock,
    hoverColorClass: "group-hover:text-secondary",
  },
  {
    id: "workspace",
    labelKey: "nav.workspace",
    icon: FolderKanban,
    hoverColorClass: "group-hover:text-primary",
  },
];

export function NavRail({ pendingCount }: { pendingCount: number }) {
  const t = useT();
  const { view, setView, gitStatus } = useUiStore();
  const branchLabel = gitStatus?.branch ?? "—";
  const [terminalError, setTerminalError] = useState("");

  return (
    <div
      className="nav-rail flex h-full flex-shrink-0 flex-col justify-between border-r border-outline-variant bg-surface-container"
      style={{ width: NAV_RAIL_WIDTH }}
    >
      <nav className="flex flex-col items-center gap-2.5 py-3" aria-label={t("nav.workspace")}>
        {RAIL_ITEMS.map(({ id, labelKey, icon: Icon, hoverColorClass }) => {
          const isActive = view === id;
          return (
            <button
              key={id}
              type="button"
              onClick={() => void setView(id)}
              title={t(labelKey)}
              aria-label={t(labelKey)}
              aria-current={isActive ? "page" : undefined}
              className={`nav-rail-item group relative flex h-10 w-10 items-center justify-center rounded-lg transition-colors ${
                isActive ? "bg-surface-container-lowest dark:bg-surface-container-high shadow-sm" : ""
              }`}
            >
              <Icon
                size={id === "agent" ? 24 : 18}
                className={
                  isActive
                    ? "text-primary drop-shadow-[0_0_5px_rgba(0,255,157,0.45)]"
                    : `text-on-surface-variant ${hoverColorClass}`
                }
              />
            </button>
          );
        })}
        <button type="button" className="nav-rail-item flex h-10 w-10 items-center justify-center rounded-lg text-on-surface-variant hover:bg-surface-container-lowest hover:text-primary" title={t("nav.terminal")} aria-label={t("nav.terminal")}
          onClick={() => { setTerminalError(""); void openTerminalWorkspace().catch(reason => setTerminalError(String(reason))); }}><SquareTerminal size={18} /></button>
        {terminalError && <div role="alert" className="absolute left-full top-4 z-50 w-72 rounded-lg bg-surface-container-high p-3 text-xs text-error">{terminalError}<button type="button" className="ml-2 underline" onClick={() => setTerminalError("")}>×</button></div>}
      </nav>

      <div className="flex flex-col items-center gap-2.5 pb-3 pt-1">
        <button
          type="button"
          onClick={() => void setView("git")}
          title={t("sidebar.footer_branch", { branch: branchLabel })}
          aria-label={t("sidebar.footer_branch", { branch: branchLabel })}
          aria-current={view === "git" ? "page" : undefined}
          className={`relative flex h-10 w-10 items-center justify-center rounded-lg transition-colors hover:bg-surface-container-lowest dark:hover:bg-surface-container-high ${view === "git" ? "bg-surface-container-lowest dark:bg-surface-container-high text-primary shadow-sm" : "text-on-surface-variant hover:text-on-surface"}`}
        >
          <GitBranch size={18} />
          {pendingCount > 0 && <span className="absolute right-1.5 top-1.5 h-1.5 w-1.5 rounded-full bg-primary" />}
        </button>
        <button
          type="button"
          onClick={() => void setView("settings")}
          title={t("nav.settings")}
          aria-label={t("nav.settings")}
          aria-current={view === "settings" ? "page" : undefined}
          className={`flex h-10 w-10 items-center justify-center rounded-lg transition-colors hover:bg-surface-container-lowest dark:hover:bg-surface-container-high ${view === "settings" ? "bg-surface-container-lowest dark:bg-surface-container-high text-primary shadow-sm" : "text-on-surface-variant hover:text-on-surface"}`}
        >
          <Settings size={18} />
        </button>
      </div>
    </div>
  );
}
