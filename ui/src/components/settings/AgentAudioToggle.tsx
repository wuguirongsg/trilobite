import { useEffect, useState } from "react";
import { useT } from "../../i18n";
import { isAgentAudioEnabled, setAgentAudioEnabled } from "../../lib/audio/agentAudio";

/**
 * 「Agent 运行时音效」开关（REQ-AUDIO-1）。
 *
 * 只影响本机播放，不改变 agent 行为；关掉后不再创建 AudioContext。
 * 偏好存 localStorage、改动即时生效，与同卡片里需要保存并重启 sidecar 的项不同，
 * 所以行结构与「任务结束前复盘」保持一致，并显式说明无需保存。
 */
export function AgentAudioToggle() {
  const t = useT();
  const [enabled, setEnabled] = useState(() => isAgentAudioEnabled());

  useEffect(() => {
    const sync = () => setEnabled(isAgentAudioEnabled());
    window.addEventListener("storage", sync);
    return () => window.removeEventListener("storage", sync);
  }, []);

  return (
    <div className="mt-5 border-t border-outline-variant/15 pt-4">
      <label className="flex cursor-pointer items-start gap-3">
        <input
          type="checkbox"
          role="switch"
          aria-label={t("settings.llm.agent_audio_title")}
          checked={enabled}
          onChange={(event) => {
            setAgentAudioEnabled(event.target.checked);
            setEnabled(event.target.checked);
          }}
          className="mt-0.5 h-4 w-4 shrink-0 accent-primary"
        />
        <span className="min-w-0">
          <span className="block text-xs font-medium text-on-surface">
            {t("settings.llm.agent_audio_title")}
          </span>
          <span className="mt-0.5 block text-2xs leading-relaxed text-on-surface-variant/40">
            {t("settings.llm.agent_audio_hint")}
          </span>
          <span className="mt-1 block text-2xs leading-relaxed text-on-surface-variant/40">
            {t("settings.llm.agent_audio_instant_hint")}
          </span>
        </span>
      </label>
    </div>
  );
}
