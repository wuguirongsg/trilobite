import type { TFunction } from "./i18n";
import type { PlatformKind } from "./utils/platform";
import { shouldShowWindowMenu } from "./utils/platform";

/**
 * 应用菜单动作契约（单一真相源）。
 *
 * - Windows / Linux：标题栏自定义菜单渲染（getAppMenu），本类型即菜单项动作域。
 * - macOS：由 Rust 原生菜单栏渲染（src-tauri/src/lib.rs setup_app_menu），
 *   其菜单项 id 经 `app-menu-action` 事件回到前端分发，必须与本类型一致。
 */
export type AppMenuAction =
  | "open-workspace"
  | "open-gallery"
  | "open-projects"
  | "open-agent"
  | "open-companion"
  | "open-terminal"
  | "open-git"
  | "open-settings"
  | "open-settings-about"
  | "search"
  | "toggle-agent-panel"
  | "minimize-window"
  | "toggle-maximize-window"
  | "hide-window"
  | "quit";

export interface AppMenuItem {
  label: string;
  action?: AppMenuAction;
  shortcut?: string;
}

export interface AppMenuSection {
  label: string;
  items: AppMenuItem[];
}

function shortcut(platform: PlatformKind, key: string): string {
  return platform === "macos" ? `⌘${key}` : `Ctrl+${key}`;
}

export function getAppMenu(platform: PlatformKind, t: TFunction): AppMenuSection[] {
  return [
    {
      label: "Trilobite",
      items: [
        { label: t("menu.about"), action: "open-settings-about" },
        { label: t("menu.settings"), action: "open-settings", shortcut: shortcut(platform, ",") },
        { label: t("menu.quit"), action: "quit", shortcut: shortcut(platform, "Q") },
      ],
    },
    {
      label: t("menu.edit"),
      items: [
        { label: t("menu.search"), action: "search", shortcut: shortcut(platform, "K") },
      ],
    },
    {
      label: t("menu.view"),
      items: [
        { label: t("menu.workspace"), action: "open-workspace" },
        { label: t("menu.gallery"), action: "open-gallery" },
        { label: t("menu.projects"), action: "open-projects" },
        { label: t("menu.agent"), action: "open-agent" },
        { label: t("menu.companion"), action: "open-companion" },
        { label: t("nav.terminal"), action: "open-terminal" },
        { label: t("menu.git"), action: "open-git" },
        { label: t("menu.ai_panel"), action: "toggle-agent-panel" },
      ],
    },
    {
      label: t("menu.window"),
      items: [
        { label: t("menu.minimize"), action: "minimize-window" },
        { label: t("menu.maximize"), action: "toggle-maximize-window" },
        { label: t("menu.hide_window"), action: "hide-window" },
      ],
    },
  ];
}

export function getWindowMenu(platform: PlatformKind, t: TFunction): AppMenuSection[] {
  return shouldShowWindowMenu(platform) ? getAppMenu(platform, t) : [];
}
