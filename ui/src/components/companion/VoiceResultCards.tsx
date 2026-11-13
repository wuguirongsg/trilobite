import { FileText, ArrowUpRight } from "lucide-react";
import { useState } from "react";
import { useT } from "../../i18n";
import { openVoiceResult, resultKey, type VoiceResultRef } from "../../lib/voice/results";
import "./voiceResults.css";

export function VoiceResultCards({ results }: { results: readonly VoiceResultRef[] }) {
  const t = useT();
  const [error, setError] = useState("");
  const [opening, setOpening] = useState("");
  const open = async (result: VoiceResultRef) => {
    setError(""); setOpening(resultKey(result));
    try { await openVoiceResult({ result_id: result.result_id, revision: result.revision }); }
    catch (cause) { setError(cause instanceof Error ? cause.message : String(cause)); }
    finally { setOpening(""); }
  };
  return <div className="voice-result-cards" aria-label={t("companion.result_cards.aria")}>
    {results.map((result) => <button type="button" key={resultKey(result)} className="voice-result-card"
      onClick={() => void open(result)} disabled={result.status === "deleted" || !!opening}>
      <FileText size={18} aria-hidden="true" />
      <span><strong>{result.title}</strong><span className="voice-result-card-meta">
        {t("companion.result_cards.meta", { revision: result.revision,
          status: result.status === "deleted" ? t("companion.result_cards.status_deleted")
            : opening === resultKey(result) ? t("companion.result_cards.status_opening") : t("companion.result_cards.status_saved") })}
      </span>{result.summary && <span className="voice-result-card-summary">{result.summary}</span>}</span>
      <ArrowUpRight size={16} aria-hidden="true" />
    </button>)}
    {error && <p role="alert" className="voice-results-error">{t("companion.result_cards.open_failed", { error })}</p>}
  </div>;
}
