import { FileText, ArrowUpRight } from "lucide-react";
import { useState } from "react";
import { openVoiceResult, resultKey, type VoiceResultRef } from "../../lib/voice/results";
import "./voiceResults.css";

export function VoiceResultCards({ results }: { results: readonly VoiceResultRef[] }) {
  const [error, setError] = useState("");
  const [opening, setOpening] = useState("");
  const open = async (result: VoiceResultRef) => {
    setError(""); setOpening(resultKey(result));
    try { await openVoiceResult({ result_id: result.result_id, revision: result.revision }); }
    catch (cause) { setError(cause instanceof Error ? cause.message : String(cause)); }
    finally { setOpening(""); }
  };
  return <div className="voice-result-cards" aria-label="本轮展示结果">
    {results.map((result) => <button type="button" key={resultKey(result)} className="voice-result-card"
      onClick={() => void open(result)} disabled={result.status === "deleted" || !!opening}>
      <FileText size={18} aria-hidden="true" />
      <span><strong>{result.title}</strong><span className="voice-result-card-meta">
        文档 · 第 {result.revision} 版 · {result.status === "deleted" ? "已删除" : opening === resultKey(result) ? "正在打开…" : "已保存"}
      </span>{result.summary && <span className="voice-result-card-summary">{result.summary}</span>}</span>
      <ArrowUpRight size={16} aria-hidden="true" />
    </button>)}
    {error && <p role="alert" className="voice-results-error">打开失败：{error}，请重试。</p>}
  </div>;
}
