import { useEffect, useState } from "react";
import {
  activateLlmProfile,
  commitSettings,
  discardSettings,
  getSettingsDraft,
  subscribeSettingsDrafts,
  type SettingsDraftView,
  type SettingsSection,
} from "../../lib/settingsControl";

/**
 * Agent 暂存的设置更改（S5）。
 *
 * 设置页和动作共用同一份草稿——这里读的就是 settingsControl 的 store，不另建
 * 表单状态，所以不会出现「界面显示新值、实际还是旧值」的隐形延迟：
 * 暂存值只在本区展示，人点「应用」才调用原控件/原保存接口。
 *
 * 人工控件本身的语义不变：主题与语言仍是点完即生效，这里只负责把 Agent 的
 * 暂存结果显式列出来。
 */
export function SettingsPendingChanges({ section }: { section: SettingsSection }) {
  const [draft, setDraft] = useState<SettingsDraftView | null>(() => getSettingsDraft(section));
  const [notice, setNotice] = useState("");

  useEffect(() => {
    const update = () => setDraft(getSettingsDraft(section));
    update();
    return subscribeSettingsDrafts(update);
  }, [section]);

  if (!draft) return null;

  const entries = Object.entries(draft.changes);
  const immediate = draft.applyMode === "immediate";

  return (
    <section className="rounded-2xl border border-primary/30 bg-primary/5 px-5 py-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="text-sm font-semibold text-on-surface">
            Agent 暂存了 {entries.length} 项更改
          </h3>
          <p className="mt-1 max-w-2xl text-2xs leading-5 text-on-surface-variant/70">
            {immediate
              ? "这些值还没有生效；点「应用」才会调用原控件立即生效。"
              : "这些值还没有保存；点「保存」才会写入配置，且不会激活模型或重启服务。"}
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => discardSettings(section, draft.draftId)}
            className="rounded-lg border border-outline-variant/40 px-3 py-1.5 text-xs font-medium text-on-surface-variant transition hover:bg-surface-container"
          >
            丢弃
          </button>
          <button
            type="button"
            onClick={() => {
              void commitSettings(section, draft.draftId, draft.revision);
            }}
            className="rounded-lg bg-primary px-3 py-1.5 text-xs font-semibold text-on-primary transition hover:bg-primary/90"
          >
            {immediate ? "应用" : "保存"}
          </button>
          {!immediate && section === "llm_profile" && (
            <button
              type="button"
              onClick={() => {
                void (async () => {
                  // 人工点按：先保存草稿再激活并重启。这不走动作账本——
                  // 它没有 Agent 运行身份，也就不存在「重启杀自己」的问题。
                  const result = await activateLlmProfile();
                  setNotice(result.summary);
                })();
              }}
              className="rounded-lg border border-primary/40 px-3 py-1.5 text-xs font-medium text-primary transition hover:bg-primary/10"
            >
              保存并激活
            </button>
          )}
        </div>
      </div>
      <dl className="mt-3 grid grid-cols-[minmax(6rem,auto)_1fr] gap-x-4 gap-y-1.5 text-xs">
        {entries.map(([key, value]) => (
          <div key={key} className="contents">
            <dt className="truncate text-on-surface-variant/60">{key}</dt>
            <dd className="font-medium text-on-surface">{JSON.stringify(value)}</dd>
          </div>
        ))}
      </dl>
      {notice && (
        <p className="mt-2 text-2xs leading-5 text-on-surface-variant/70">{notice}</p>
      )}
    </section>
  );
}
