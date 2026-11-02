import { EventMemorySection } from "./EventMemorySection";
import { LongTermMemorySection } from "./LongTermMemorySection";

/**
 * 设置「记忆」页。
 *
 * 两层职责分开：
 * - 长期记忆（REQ-165/167）：core 两块 Markdown 常驻上下文 + 按天归档 + 每日归纳。
 * - 事件账本：主动感知的原料；不再进入上下文，只作检索与归纳参考。
 */
export function SettingsMemoryTab() {
  return (
    <div className="flex flex-col gap-6">
      <LongTermMemorySection />
      <div className="border-t border-outline-variant/40 pt-4">
        <EventMemorySection />
      </div>
    </div>
  );
}
