import { useEffect, useState } from "react";
import { REPLY_GATE_CHANGED_EVENT, isReplyGateEnabled, setReplyGateEnabled } from "../../lib/voice/addresseeSettings";
import { useT } from "../../i18n";

/**
 * 「接话判断」开关（REQ-195）。
 *
 * 关掉时语音会话回到原来的行为：每句话都回应，被打断也照旧回答；
 * 打开后先判断这句是不是对它说的，跟别人说的话只进上下文、不出声。
 */
export function VoiceReplyGateToggle() {
  const t = useT();
  const [enabled, setEnabled] = useState(() => isReplyGateEnabled());

  useEffect(() => {
    const sync = () => setEnabled(isReplyGateEnabled());
    window.addEventListener(REPLY_GATE_CHANGED_EVENT, sync);
    window.addEventListener("storage", sync);
    return () => {
      window.removeEventListener(REPLY_GATE_CHANGED_EVENT, sync);
      window.removeEventListener("storage", sync);
    };
  }, []);

  return (
    <div className="border-t border-outline-variant/20 px-4 py-4">
      <label className="flex cursor-pointer items-start justify-between gap-4">
        <span className="min-w-0">
          <span className="text-xs font-medium text-on-surface">{t("settings.llm.reply_gate.title")}</span>
          <span className="mt-1 block text-2xs leading-relaxed text-on-surface-variant/50">
            {t("settings.llm.reply_gate.hint")}
          </span>
        </span>
        <input
          type="checkbox"
          role="switch"
          aria-label={t("settings.llm.reply_gate.title")}
          checked={enabled}
          onChange={(event) => {
            setReplyGateEnabled(event.target.checked);
            setEnabled(event.target.checked);
          }}
          className="mt-0.5 h-4 w-4 shrink-0 accent-primary"
        />
      </label>
    </div>
  );
}
