import { useState } from "react";
import { useT, type I18nKey } from "../../i18n";
import { EventMemorySection } from "./EventMemorySection";
import { SystemEventSection } from "./SystemEventSection";

type TabKey = "system" | "legacy";

const TABS: { key: TabKey; labelKey: I18nKey }[] = [
  { key: "system", labelKey: "settings.memory.system_events.tab_system" },
  { key: "legacy", labelKey: "settings.memory.system_events.tab_legacy" },
];

/**
 * 设置「事件」页：默认展示系统真实事件，旧的「扫描 + 模型归纳」事件单独一个 Tab。
 *
 * 两者语义完全不同，混在一个列表里会让人（和智能体）分不清哪条是事实、哪条是推断。
 */
export function EventsPanel() {
  const t = useT();
  const [tab, setTab] = useState<TabKey>("system");

  return (
    <div className="w-full space-y-4">
      <div className="flex w-fit items-center gap-1 rounded-lg bg-surface-container-low p-1">
        {TABS.map((item) => (
          <button
            key={item.key}
            type="button"
            onClick={() => setTab(item.key)}
            className={`rounded-md px-3 py-1.5 text-xs transition-colors ${
              tab === item.key
                ? "bg-surface-container-high text-on-surface"
                : "text-on-surface-variant hover:text-on-surface"
            }`}
          >
            {t(item.labelKey)}
          </button>
        ))}
      </div>
      {tab === "system" ? <SystemEventSection /> : <EventMemorySection />}
    </div>
  );
}
