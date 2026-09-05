import type { TFunction } from "./i18n";
import type { PlatformKind } from "./utils/platform";
import { shouldShowWindowMenu } from "./utils/platform";

export type AppMenuAction =
  | "new-note"
  | "new-folder"
  | "open-workspace"
  | "open-gallery"
  | "open-agent"
  | "open-capture"
  | "open-git"
  | "open-settings"
  | "search"
  | "find-in-page"
  | "commit"
  | "sync"
  | "toggle-right-panel"
  | "toggle-agent-panel"
  | "quick-capture"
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

function shiftedShortcut(platform: PlatformKind, key: string): string {
  return platform === "macos" ? `⌘⇧${key}` : `Ctrl+Shift+${key}`;
}

export function getAppMenu(platform: PlatformKind, t: TFunction): AppMenuSection[] {
  return [
    {
      label: "Trilobite",
      items: [
        { label: t("menu.search"), action: "search", shortcut: shortcut(platform, "K") },
        { label: t("menu.about"), action: "open-settings" },
        { label: t("menu.quit"), action: "quit", shortcut: shortcut(platform, "Q") },
      ],
    },
    {
      label: t("menu.file"),
      items: [
        { label: t("menu.new_note"), action: "new-note", shortcut: shortcut(platform, "N") },
        { label: t("menu.new_folder"), action: "new-folder" },
        { label: t("menu.quick_capture"), action: "quick-capture", shortcut: shiftedShortcut(platform, "Space") },
        { label: t("menu.commit"), action: "commit" },
        { label: t("menu.sync"), action: "sync" },
      ],
    },
    {
      label: t("menu.edit"),
      items: [
        { label: t("menu.find_in_page"), action: "find-in-page", shortcut: shortcut(platform, "F") },
      ],
    },
    {
      label: t("menu.view"),
      items: [
        { label: t("menu.workspace"), action: "open-workspace" },
        { label: t("menu.gallery"), action: "open-gallery" },
        { label: t("menu.agent"), action: "open-agent" },
        { label: t("menu.capture"), action: "open-capture" },
        { label: t("menu.git"), action: "open-git" },
        { label: t("menu.settings"), action: "open-settings" },
      ],
    },
    {
      label: t("menu.note"),
      items: [
        { label: t("menu.right_panel"), action: "toggle-right-panel" },
        { label: t("menu.ai_panel"), action: "toggle-agent-panel" },
      ],
    },
    {
      label: t("menu.window"),
      items: [
        { label: t("menu.hide_window"), action: "hide-window" },
      ],
    },
    {
      label: t("menu.help"),
      items: [
        { label: t("menu.about"), action: "open-settings" },
      ],
    },
  ];
}

export function getWindowMenu(platform: PlatformKind, t: TFunction): AppMenuSection[] {
  return shouldShowWindowMenu(platform) ? getAppMenu(platform, t) : [];
}
