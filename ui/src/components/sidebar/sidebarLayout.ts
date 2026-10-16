/**
 * 侧边栏几何与内容映射（REQ-72）。
 *
 * 结构：常驻图标栏（固定宽度）+ 可选面板。面板宽度是唯一可拖拽调整的值；
 * 面板是否出现、出现哪一个列表，由 `sidebarPanelContent(view)` 决定。
 */
export const SIDEBAR_WIDTH_KEY = "tlb-sidebar-width";

export const SIDEBAR_MIN_WIDTH = 200;
/** 上限放宽到 800px：文件树在深层目录下需要更宽的横向空间（REQ-95）。 */
export const SIDEBAR_MAX_WIDTH = 800;
export const SIDEBAR_DEFAULT_WIDTH = 260;

/** 常驻图标栏宽度（px）。与 NavRail 的实际宽度保持一致。 */
export const NAV_RAIL_WIDTH = 48;

export type SidebarViewId = "workspace" | "gallery" | "projects" | "agent" | "git" | "settings";

export type SidebarPanelContent = "chats" | "files" | null;

/** 图标栏自上而下的顺序（REQ-72 用户确认：Agent 置顶、工作区排在项目空间下面）。 */
export const NAV_RAIL_ORDER: SidebarViewId[] = ["agent", "gallery", "projects", "workspace"];

/**
 * 当前视图对应的面板内容。只有 Agent（对话）与工作区（Files）拥有面板；
 * 其余视图只保留图标栏，不残留空面板或上一个列表（REQ-72）。
 */
export function sidebarPanelContent(view: SidebarViewId): SidebarPanelContent {
  if (view === "agent") return "chats";
  if (view === "workspace") return "files";
  return null;
}

export function clampSidebarWidth(width: number): number {
  return Math.round(Math.max(SIDEBAR_MIN_WIDTH, Math.min(width, SIDEBAR_MAX_WIDTH)));
}

export function readStoredNumber(key: string, fallback: number): number {
  try {
    const saved = localStorage.getItem(key);
    if (!saved) return fallback;
    const parsed = Number(saved);
    if (!Number.isFinite(parsed)) return fallback;
    return parsed;
  } catch {
    return fallback;
  }
}

export function persistNumber(key: string, value: number): void {
  try {
    localStorage.setItem(key, String(value));
  } catch {
    // ignore quota / private mode
  }
}

export function readSidebarWidth(): number {
  return clampSidebarWidth(readStoredNumber(SIDEBAR_WIDTH_KEY, SIDEBAR_DEFAULT_WIDTH));
}
