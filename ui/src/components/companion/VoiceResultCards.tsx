import { FileText, ArrowUpRight, Presentation } from "lucide-react";
import { useState } from "react";
import { useT } from "../../i18n";
import { openVoiceResult, resultKey, type VoiceResultRef } from "../../lib/voice/results";
import "./voiceResults.css";

/** 卡片摘要只做一行预览：正文里的 markdown 记号（标题井号、引用、表格竖线）必须剥掉，
 *  否则卡片上会露出一串 `# 标题 > 来源 | 日期 |` 的源码。原文一个字都不改，只清洗展示。 */
function plainSummary(raw?: string): string {
  if (!raw) return "";
  const text = raw
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/^#{1,6}\s+/gm, "")
    .replace(/^>\s?/gm, "")
    .replace(/^\s*[-*+]\s+/gm, "")
    .replace(/^\s*\d+\.\s+/gm, "")
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/[*_`~|]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  return text.length > 160 ? `${text.slice(0, 160)}…` : text;
}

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
    {results.map((result) => {
      const summary = plainSummary(result.summary);
      return <button type="button" key={resultKey(result)} className="voice-result-card"
        onClick={() => void open(result)} disabled={result.status === "deleted" || !!opening}>
        {result.renderer === "excalidraw" ? <Presentation size={16} aria-hidden="true" /> : <FileText size={16} aria-hidden="true" />}
        <span><strong>{result.title}</strong><span className="voice-result-card-meta">
          {result.renderer === "excalidraw" && `${t("companion.presentation.whiteboard")} · `}
          {t("companion.result_cards.meta", { revision: result.revision,
            status: result.status === "deleted" ? t("companion.result_cards.status_deleted")
              : opening === resultKey(result) ? t("companion.result_cards.status_opening") : t("companion.result_cards.status_saved") })}
        </span>{summary && <span className="voice-result-card-summary">{summary}</span>}</span>
        <ArrowUpRight size={15} aria-hidden="true" />
      </button>;
    })}
    {error && <p role="alert" className="voice-results-error">{t("companion.result_cards.open_failed", { error })}</p>}
  </div>;
}
