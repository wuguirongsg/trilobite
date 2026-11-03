import { useEffect, useId, useState } from "react";
import { companionRuntimeSettings } from "../companion/companionMessagesClient";
import { useT } from "../../i18n";

export function CompanionConcurrencySettings() {
  const t = useT();
  const id = useId();
  const [saved, setSaved] = useState<number | null>(null);
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [loadKey, setLoadKey] = useState(0);
  useEffect(() => {
    let active = true;
    setBusy(true);
    setError("");
    void companionRuntimeSettings().then((settings) => {
      if (active) { setSaved(settings.max_parallel_a_per_goal); setValue(String(settings.max_parallel_a_per_goal)); }
    }).catch((cause) => { if (active) setError(String(cause)); })
      .finally(() => { if (active) setBusy(false); });
    return () => { active = false; };
  }, [loadKey]);
  const number = Number(value);
  const valid = /^\d+$/.test(value) && Number.isSafeInteger(number) && number >= 1 && number <= 2147483647;
  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (!valid || saved === null || busy) return;
    setBusy(true); setError(""); setConfirmed(false);
    try {
      const settings = await companionRuntimeSettings(number);
      setSaved(settings.max_parallel_a_per_goal);
      setValue(String(settings.max_parallel_a_per_goal));
      setConfirmed(true);
    } catch (cause) { setError(String(cause)); }
    finally { setBusy(false); }
  }
  return <form onSubmit={(event) => void save(event)} className="space-y-3 border-t border-outline-variant pt-5" aria-labelledby={`${id}-title`}>
    <h3 id={`${id}-title`} className="text-sm font-semibold text-on-surface">{t("settings.companion.title")}</h3>
    <label htmlFor={id} className="block text-xs font-medium text-on-surface">{t("settings.companion.limit")}</label>
    <div className="flex flex-wrap items-center gap-3">
      <input id={id} type="number" min={1} max={2147483647} step={1} value={value}
        disabled={busy || saved === null} aria-describedby={`${id}-hint`} aria-invalid={saved !== null && !valid}
        onChange={(event) => { setValue(event.target.value); setConfirmed(false); }}
        className="h-10 w-24 rounded-md border border-outline-variant bg-surface px-3 text-sm text-on-surface focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary disabled:opacity-50" />
      <button type="submit" disabled={busy || saved === null || !valid || saved === number}
        className="h-10 rounded-md bg-primary px-4 text-xs font-medium text-on-primary hover:opacity-90 focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary disabled:opacity-50">
        {t(busy ? "settings.companion.loading" : "settings.companion.save")}
      </button>
      {saved === null && !busy && <button type="button" onClick={() => setLoadKey((key) => key + 1)} className="text-xs text-primary underline">{t("settings.companion.retry")}</button>}
    </div>
    <p id={`${id}-hint`} className="max-w-prose text-xs leading-relaxed text-on-surface-variant">{t("settings.companion.hint")}</p>
    {saved !== null && !valid && <p role="alert" className="text-xs text-error">{t("settings.companion.invalid")}</p>}
    {error && <p role="alert" className="break-words text-xs text-error">{t("settings.companion.failed")} {error}</p>}
    {confirmed && <p role="status" className="text-xs text-on-surface-variant">{t("settings.companion.saved")}</p>}
  </form>;
}
