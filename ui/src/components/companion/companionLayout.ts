/**
 * 伙伴工作台的三列几何（REQ-139）。
 *
 * 左栏（会话列表）与右栏（A 执行台）的宽度都可拖拽调整，中间对话栏是剩下的 1fr。
 * 三条钳制规则共用同一份常量：既挡住"拖到没有"，也保证中间栏始终留有可用宽度，
 * 避免拖宽两侧后正文与输入区被挤成一条缝。窗口宽度显式传入（而不是读 window），
 * 让这条规则可以被单测覆盖。
 */
export const COMPANION_PANES_KEY = "tlb-companion-pane-widths";

export const SIDEBAR_DEFAULT_WIDTH = 232;
export const SIDEBAR_MIN_WIDTH = 176;
export const SIDEBAR_MAX_WIDTH = 420;
export const TASKS_DEFAULT_WIDTH = 380;
export const TASKS_MIN_WIDTH = 280;
export const TASKS_MAX_WIDTH = 760;
/** 中间对话栏的最小可用宽度：拖两侧都要保住它。 */
export const CHAT_MIN_WIDTH = 360;

export interface CompanionPaneWidths {
  sidebar: number;
  tasks: number;
}

export const DEFAULT_PANE_WIDTHS: CompanionPaneWidths = {
  sidebar: SIDEBAR_DEFAULT_WIDTH,
  tasks: TASKS_DEFAULT_WIDTH,
};

function clampRange(value: number, min: number, max: number): number {
  if (!Number.isFinite(value)) return min;
  return Math.round(Math.max(min, Math.min(value, max)));
}

/**
 * 钳制左栏宽度。上限同时受绝对上限与"给中间栏留够 CHAT_MIN_WIDTH"约束；
 * 视口太窄时下限优先（宁可压缩中间栏，也不要拖不动）。
 */
export function clampSidebarWidth(width: number, viewportWidth: number, tasksWidth: number): number {
  const room = viewportWidth - tasksWidth - CHAT_MIN_WIDTH;
  const max = Math.max(SIDEBAR_MIN_WIDTH, Math.min(SIDEBAR_MAX_WIDTH, room));
  return clampRange(width, SIDEBAR_MIN_WIDTH, max);
}

/** 钳制右栏宽度，规则与左栏镜像。 */
export function clampTasksWidth(width: number, viewportWidth: number, sidebarWidth: number): number {
  const room = viewportWidth - sidebarWidth - CHAT_MIN_WIDTH;
  const max = Math.max(TASKS_MIN_WIDTH, Math.min(TASKS_MAX_WIDTH, room));
  return clampRange(width, TASKS_MIN_WIDTH, max);
}

/**
 * 解析持久化的两栏宽度。
 * 缺字段、类型不对、JSON 损坏都整条回落默认——布局记忆不该让工作台打不开。
 */
export function parsePaneWidths(raw: string | null): CompanionPaneWidths {
  if (!raw) return DEFAULT_PANE_WIDTHS;
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object") return DEFAULT_PANE_WIDTHS;
    const record = parsed as Record<string, unknown>;
    return {
      sidebar: typeof record.sidebar === "number" ? record.sidebar : SIDEBAR_DEFAULT_WIDTH,
      tasks: typeof record.tasks === "number" ? record.tasks : TASKS_DEFAULT_WIDTH,
    };
  } catch {
    return DEFAULT_PANE_WIDTHS;
  }
}

/** 一次拖拽后写回持久化；隐私模式/配额不足时静默放弃（只影响记忆，不影响本次布局）。 */
export function savePaneWidths(widths: CompanionPaneWidths): void {
  try {
    localStorage.setItem(COMPANION_PANES_KEY, JSON.stringify(widths));
  } catch {
    // ignore
  }
}
