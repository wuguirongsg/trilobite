/**
 * 右侧运行时（Agent）面板的几何（REQ-95）。
 *
 * 与 sidebarLayout 对称：面板宽度是唯一可拖拽调整的值。
 * 上限原为 480px / 视口 50%，用户在宽屏下反馈太窄；现放宽到 960px / 视口 60%，
 * 仍保留视口比例这一层保护，避免在窄窗口里把编辑区挤没。
 */
export const AGENT_PANEL_WIDTH_KEY = "tlb-agent-panel-width";

export const AGENT_PANEL_DEFAULT_WIDTH = 360;
export const AGENT_PANEL_MIN_WIDTH = 320;
export const AGENT_PANEL_MAX_WIDTH = 960;
export const AGENT_PANEL_MAX_VIEWPORT_RATIO = 0.6;

/**
 * 把宽度钳制到 [MIN, min(视口比例上限, 绝对上限)]。
 * viewportWidth 显式传入（而不是读 window），让这条规则可被单测覆盖。
 */
export function clampAgentPanelWidth(width: number, viewportWidth: number): number {
  const ratioLimit = viewportWidth * AGENT_PANEL_MAX_VIEWPORT_RATIO;
  const maxWidth = Math.min(ratioLimit, AGENT_PANEL_MAX_WIDTH);
  return Math.round(Math.max(AGENT_PANEL_MIN_WIDTH, Math.min(width, maxWidth)));
}
