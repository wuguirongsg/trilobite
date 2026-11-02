import { LongTermMemorySection } from "./LongTermMemorySection";

/**
 * 设置「记忆」页：只放长期记忆。
 *
 * 两层职责分开（REQ-165/167）：
 * - core：memory.md（决策/经验/坑/客观事实）+ user.md（偏好），随每轮对话注入上下文，硬预算。
 * - 按天归档：memory/daily/YYYY-MM-DD.md，不常驻，需要时用 search_memory 检索。
 *
 * 事件账本是主动感知的原料，不进入上下文，已挪到「设置 → 事件明细」单独一页。
 */
export function SettingsMemoryTab() {
  return <LongTermMemorySection />;
}
