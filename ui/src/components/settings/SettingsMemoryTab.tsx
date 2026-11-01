import { EventMemorySection } from "./EventMemorySection";

/**
 * 设置「记忆」页。
 *
 * 旧「Agent 记忆」（偏好/事实条目与 remember/recall 工具）已整体移除；
 * 记忆只由事件层承担：结构化事件账本 + 总体概览 + 按需检索工具。
 */
export function SettingsMemoryTab() {
  return <EventMemorySection />;
}
