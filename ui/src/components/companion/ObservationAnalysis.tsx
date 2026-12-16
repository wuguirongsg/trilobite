import { useEffect, useRef, useState, type MutableRefObject } from "react";
import { useT } from "../../i18n";
import { analyzeChanges, targetModel, type Review, type Target } from "../../lib/observation/analysis";
import { visualStatus } from "../../lib/observation/control";

export type Analysis = ReturnType<typeof analyzeChanges>;

export function ObservationAnalysis({ analysis, onReview, onEnabled, initialCondition = "", automatic = false, compact = false, maxAnalyses = 20 }: {
  analysis: MutableRefObject<Analysis | undefined>;
  onReview: Review;
  onEnabled: (value: boolean) => void;
  initialCondition?: string;
  automatic?: boolean;
  compact?: boolean;
  maxAnalyses?: number;
}) {
  const t = useT();
  const [target, setTarget] = useState<Target>();
  const [condition, setCondition] = useState(initialCondition);
  const [count, setCount] = useState(0);
  const [limit, setLimit] = useState(automatic ? maxAnalyses : 20);
  const [enabled, setEnabled] = useState(false);
  const [failed, setFailed] = useState(false);
  const [loading, setLoading] = useState(false);
  const lookup = useRef<AbortController>();
  const attemptCount = useRef(0);

  useEffect(() => () => {
    lookup.current?.abort();
    analysis.current?.stop();
    analysis.current = undefined;
    onEnabled(false);
  }, [analysis, onEnabled]);

  async function configure() {
    lookup.current?.abort();
    const controller = new AbortController();
    lookup.current = controller;
    setLoading(true);
    setFailed(false);
    try {
      const model = await targetModel(controller.signal);
      if (!controller.signal.aborted) setTarget(model);
    } catch {
      if (!controller.signal.aborted) setFailed(true);
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }

  function enable() {
    if (!target || !condition.trim() || analysis.current) return;
    visualStatus.condition = condition.trim();
    attemptCount.current = 0;
    analysis.current = analyzeChanges(target, condition.trim(), limit, (event, result) => {
      if (result === "failed") { setFailed(true); visualStatus.analyzing = false; }
      if (typeof result !== "string" && attemptCount.current >= limit) visualStatus.analyzing = false;
      onReview(event, result);
    }, attempts => { setCount(attempts); attemptCount.current = attempts; });
    setEnabled(true);
    onEnabled(true);
  }

  function toggle() {
    if (enabled) {
      analysis.current?.stop();
      analysis.current = undefined;
      setTarget(undefined);
      setEnabled(false);
      onEnabled(false);
      setCount(0);
      setFailed(false);
    } else {
      enable();
    }
  }

  useEffect(() => {
    if (automatic && target && !enabled && initialCondition.trim()) enable();
  });

  // 语音下发的观察目标：先把模型目标预取回来并预填条件，
  // 是否同意发送画面仍由用户点「同意发送并分析」决定。
  useEffect(() => {
    if (!initialCondition.trim() || target || loading) return;
    void configure();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialCondition]);

  if (!target) return (
    <div className="flex items-center gap-3 text-xs">
      <button type="button" disabled={loading} onClick={() => void configure()}
        className="rounded-lg border border-outline-variant px-3 py-2 text-primary">{t("companion.observation.configure")}</button>
      {failed && <span role="alert">{t("companion.observation.failed")}</span>}
    </div>
  );
  return (
    <div className="flex flex-col gap-2 rounded-xl bg-surface-container p-3">
      {compact && <p className="text-xs">{condition}</p>}
      <div style={compact ? { display: "none" } : undefined} className="flex items-center gap-2 text-sm">
        <input aria-label={t("companion.observation.condition")} placeholder={t("companion.observation.condition")}
          maxLength={300} disabled={enabled} value={condition} onChange={e => setCondition(e.target.value)}
          className="min-w-0 flex-1 rounded-lg border border-outline-variant bg-surface px-3 py-2" />
        <select value={limit} disabled={enabled} onChange={e => setLimit(Number(e.target.value))}
          className="rounded-lg bg-surface p-2" aria-label={t("companion.observation.budget")}>
          {[1, 5, 20, 50].map(n => <option value={n} key={n}>{t("companion.observation.budget")} {n}</option>)}
        </select>
        <button type="button" disabled={!enabled && !condition.trim()} onClick={toggle}
          className="rounded-lg bg-primary px-3 py-2 text-on-primary disabled:opacity-40">
          {t(enabled ? "companion.observation.disable" : "companion.observation.enable")}
        </button>
      </div>
      <p className="break-words text-xs text-on-surface-variant">
        {target.name}{!compact && <> · {count}/{limit}</>}
        {!compact && t(target.engine === "jev" ? "companion.observation.disclose_jev" : "companion.observation.disclose")}
        {!failed && count >= limit && <span role="status"> · {t("companion.observation.exhausted")}</span>}
        {failed && <span role="alert"> · {t("companion.observation.failed")}</span>}
      </p>
    </div>
  );
}
