import { useEffect, useState } from "react";
import { api } from "../../lib/tauri";
import { requestSidecarJson, resolveSidecarPort } from "../../lib/sidecar";

type JudgeVerdict = "yes" | "no" | "uncertain";

interface EvaluateResponse {
  ok: boolean;
  model?: string;
  elapsed_ms: number;
  thresholds: { no: number; yes: number };
  results: Record<string, { answer: Record<string, unknown>; verdict: JudgeVerdict | null }>;
}

interface ProbeResponse {
  ok: boolean;
  elapsed_ms: number;
  models: Array<{ id?: string; name?: string }>;
  base_url: string;
}

const QUESTION_LABELS: Record<string, string> = {
  wake_name: "叫了名字",
  addressed: "在对我说话",
  third_party: "在跟别人说",
  follows_up: "延续上一轮",
  urgent: "要求立刻回应",
};

const VERDICT_TEXT: Record<JudgeVerdict, string> = {
  yes: "是",
  no: "否",
  uncertain: "不确定",
};

/**
 * 判断模型（TypeSafe Jev）设置。
 *
 * Jev 是判定模型：只返回概率，不生成文本，因此不走聊天 Provider 目录。
 * 这里只负责「配置 + 实测」——语音是否采纳判定属 REQ-193，本面板不改变现有行为。
 */
export function JudgmentModelSettings() {
  const [loading, setLoading] = useState(true);
  const [enabled, setEnabled] = useState(false);
  const [model, setModel] = useState("jev-latest");
  const [baseUrl, setBaseUrl] = useState("https://api.typesafe.ai/v1");
  const [keyDraft, setKeyDraft] = useState("");
  const [hasKey, setHasKey] = useState(false);
  const [saving, setSaving] = useState(false);
  const [probing, setProbing] = useState(false);
  const [restarting, setRestarting] = useState(false);
  const [evaluating, setEvaluating] = useState(false);
  const [feedback, setFeedback] = useState("");
  const [sample, setSample] = useState("小T，帮我看下现在几点了");
  const [result, setResult] = useState<EvaluateResponse | null>(null);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const [config, keyPresent] = await Promise.all([
          api.getJudgmentConfig(),
          api.hasApiKey("typesafe"),
        ]);
        if (cancelled) return;
        setEnabled(Boolean(config.enabled));
        setModel(config.model || "jev-latest");
        setBaseUrl(config.base_url || "https://api.typesafe.ai/v1");
        setHasKey(Boolean(keyPresent));
      } catch (error) {
        if (!cancelled) setFeedback(`读取配置失败：${String(error)}`);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  async function saveConfig() {
    setSaving(true);
    setFeedback("");
    try {
      await api.setJudgmentConfig(enabled, "typesafe", model.trim(), baseUrl.trim());
      setFeedback("已保存。开关与模型无需重启即可生效；Key 需要重启 AI 引擎后才能被判定服务读到。");
    } catch (error) {
      setFeedback(`保存失败：${String(error)}`);
    } finally {
      setSaving(false);
    }
  }

  async function saveKey() {
    if (!keyDraft.trim()) {
      setFeedback("请先填写 API Key");
      return;
    }
    setSaving(true);
    setFeedback("");
    try {
      await api.setApiKey("typesafe", keyDraft.trim());
      setHasKey(true);
      setKeyDraft("");
      // 与聊天 Provider 的「保存并启用」保持一致：Key 在同一操作里注入并生效，
      // 否则用户会误以为「保存成功但测试失败」是配置写错了。
      setFeedback("Key 已保存，正在重启 AI 引擎以注入…");
      try {
        await api.restartSidecar();
      } catch (restartError) {
        setFeedback(
          `Key 已保存，但重启 AI 引擎失败：${String(restartError)}。请手动点「重启 AI 引擎并重试」。`,
        );
        return;
      }
      await probe();
    } catch (error) {
      setFeedback(`保存 Key 失败：${String(error)}`);
    } finally {
      setSaving(false);
    }
  }

  async function restartEngine() {
    setRestarting(true);
    setFeedback("正在重启 AI 引擎…");
    try {
      await api.restartSidecar();
      setFeedback("AI 引擎已重启，正在重试连接…");
      await probe();
    } catch (error) {
      setFeedback(`重启失败：${String(error)}`);
    } finally {
      setRestarting(false);
    }
  }

  async function probe() {
    setProbing(true);
    setFeedback("");
    try {
      const port = await resolveSidecarPort();
      const data = await requestSidecarJson<ProbeResponse>(port, "/judgment/probe", {
        method: "POST",
        body: { model: model.trim() || null, base_url: baseUrl.trim() || null },
      });
      const ids = data.models.map((item) => item.id || item.name || "?").join("、");
      setFeedback(`连接正常（${data.elapsed_ms} ms）。可用模型：${ids || "未返回"}`);
    } catch (error) {
      setFeedback(`连接失败：${String(error)}`);
    } finally {
      setProbing(false);
    }
  }

  async function runSample() {
    if (!sample.trim()) return;
    setEvaluating(true);
    setFeedback("");
    setResult(null);
    try {
      const port = await resolveSidecarPort();
      const data = await requestSidecarJson<EvaluateResponse>(port, "/judgment/evaluate", {
        method: "POST",
        body: {
          state: sample.trim(),
          preset: "voice_addressee",
          model: model.trim() || null,
          base_url: baseUrl.trim() || null,
        },
      });
      setResult(data);
    } catch (error) {
      setFeedback(`试跑失败：${String(error)}`);
    } finally {
      setEvaluating(false);
    }
  }

  return (
    <div className="border-t border-outline-variant/20 px-4 py-4">
      <div className="flex items-baseline justify-between gap-3">
        <h4 className="text-xs font-medium text-on-surface">判断模型（TypeSafe Jev）</h4>
        <span className="text-2xs text-on-surface-variant/35">
          只做判定、不生成文本；默认关闭，不影响现有语音
        </span>
      </div>

      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        <label className="flex items-center gap-2 text-xs text-on-surface">
          <input
            type="checkbox"
            checked={enabled}
            disabled={loading}
            onChange={(event) => setEnabled(event.target.checked)}
          />
          启用判断模型
        </label>
        <label className="block">
          <span className="mb-1.5 block text-2xs text-on-surface-variant/45">模型 id</span>
          <input
            className="w-full rounded border border-outline-variant/30 bg-surface px-2 py-1.5 text-xs"
            value={model}
            disabled={loading}
            onChange={(event) => setModel(event.target.value)}
            placeholder="jev-latest"
          />
        </label>
        <label className="block sm:col-span-2">
          <span className="mb-1.5 block text-2xs text-on-surface-variant/45">
            Endpoint（官方为 api.typesafe.ai/v1；后续接聚合渠道时可改）
          </span>
          <input
            className="w-full rounded border border-outline-variant/30 bg-surface px-2 py-1.5 text-xs"
            value={baseUrl}
            disabled={loading}
            onChange={(event) => setBaseUrl(event.target.value)}
          />
        </label>
        <label className="block sm:col-span-2">
          <span className="mb-1.5 flex items-baseline justify-between gap-3">
            <span className="text-2xs text-on-surface-variant/45">API Key</span>
            <span className="text-2xs text-on-surface-variant/35">
              {hasKey ? "已保存（系统安全存储）" : "未配置"}
            </span>
          </span>
          <div className="flex gap-2">
            <input
              type="password"
              className="min-w-0 flex-1 rounded border border-outline-variant/30 bg-surface px-2 py-1.5 text-xs"
              value={keyDraft}
              onChange={(event) => setKeyDraft(event.target.value)}
              placeholder={hasKey ? "已保存，留空则不修改" : "粘贴 TypeSafe API Key"}
            />
            <button
              type="button"
              className="rounded border border-outline-variant/30 px-3 py-1.5 text-xs"
              disabled={saving}
              onClick={() => void saveKey()}
            >
              保存 Key
            </button>
          </div>
        </label>
      </div>

      <div className="mt-3 flex flex-wrap gap-2">
        <button
          type="button"
          className="rounded bg-primary px-3 py-1.5 text-xs text-on-primary"
          disabled={saving || loading}
          onClick={() => void saveConfig()}
        >
          保存配置
        </button>
        <button
          type="button"
          className="rounded border border-outline-variant/30 px-3 py-1.5 text-xs"
          disabled={probing || loading}
          onClick={() => void probe()}
        >
          {probing ? "测试中…" : "测试连接"}
        </button>
        <button
          type="button"
          className="rounded border border-outline-variant/30 px-3 py-1.5 text-xs"
          disabled={restarting || loading}
          onClick={() => void restartEngine()}
        >
          {restarting ? "重启中…" : "重启 AI 引擎并重试"}
        </button>
      </div>

      <div className="mt-4 border-t border-outline-variant/20 pt-3">
        <span className="text-2xs text-on-surface-variant/45">
          试跑：用一句话看它怎么判（预设 5 个原子问题）
        </span>
        <textarea
          className="mt-1.5 w-full rounded border border-outline-variant/30 bg-surface px-2 py-1.5 text-xs"
          rows={2}
          value={sample}
          onChange={(event) => setSample(event.target.value)}
        />
        <button
          type="button"
          className="mt-2 rounded border border-outline-variant/30 px-3 py-1.5 text-xs"
          disabled={evaluating}
          onClick={() => void runSample()}
        >
          {evaluating ? "判定中…" : "试跑判定"}
        </button>

        {result ? (
          <div className="mt-3 rounded border border-outline-variant/20 p-3">
            <div className="text-2xs text-on-surface-variant/45">
              {result.model ? `模型 ${result.model} · ` : ""}
              {result.elapsed_ms} ms · 阈值 {result.thresholds.no} / {result.thresholds.yes}
            </div>
            <ul className="mt-2 space-y-1">
              {Object.entries(result.results).map(([qid, item]) => {
                const raw = (item.answer as { noul?: number }).noul;
                return (
                  <li key={qid} className="flex items-center justify-between text-xs">
                    <span className="text-on-surface">{QUESTION_LABELS[qid] ?? qid}</span>
                    <span className="text-on-surface-variant/60">
                      {typeof raw === "number" ? raw.toFixed(2) : "—"} ·{" "}
                      {item.verdict ? VERDICT_TEXT[item.verdict] : "—"}
                    </span>
                  </li>
                );
              })}
            </ul>
          </div>
        ) : null}
      </div>

      {feedback ? <p className="mt-3 text-2xs text-on-surface-variant/60">{feedback}</p> : null}
    </div>
  );
}
