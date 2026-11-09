import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { Brain, CheckCircle2, CircleAlert, KeyRound, Loader2, Play, Server } from "lucide-react";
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
  /** 网关不提供 GET /models 时，服务端降级成一次最小判定并在这里说明原因。 */
  note?: string | null;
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
  const [feedbackTone, setFeedbackTone] = useState<"info" | "error">("info");
  const [sample, setSample] = useState("小T，帮我看下现在几点了");
  const [result, setResult] = useState<EvaluateResponse | null>(null);

  function notify(message: string, tone: "info" | "error" = "info") {
    setFeedback(message);
    setFeedbackTone(tone);
  }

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
        if (!cancelled) notify(`读取配置失败：${String(error)}`, "error");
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
      notify("已保存。开关与模型无需重启即可生效；Key 需要重启 AI 引擎后才能被判定服务读到。");
    } catch (error) {
      notify(`保存失败：${String(error)}`, "error");
    } finally {
      setSaving(false);
    }
  }

  async function saveKey() {
    if (!keyDraft.trim()) {
      notify("请先填写 API Key", "error");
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
      notify("Key 已保存，正在重启 AI 引擎以注入…");
      try {
        await api.restartSidecar();
      } catch (restartError) {
        notify(
          `Key 已保存，但重启 AI 引擎失败：${String(restartError)}。请手动点「重启 AI 引擎并重试」。`,
          "error",
        );
        return;
      }
      await probe();
    } catch (error) {
      notify(`保存 Key 失败：${String(error)}`, "error");
    } finally {
      setSaving(false);
    }
  }

  async function restartEngine() {
    setRestarting(true);
    notify("正在重启 AI 引擎…");
    try {
      await api.restartSidecar();
      notify("AI 引擎已重启，正在重试连接…");
      await probe();
    } catch (error) {
      notify(`重启失败：${String(error)}`, "error");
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
      // 网关没有 /models 时，服务端降级探测会带回 note；此时模型清单本就拿不到，
      // 不能再显示"未返回"，那会被误读成签名有问题。
      if (data.note) {
        notify(`连接正常（${data.elapsed_ms} ms）。${data.note}`);
      } else {
        notify(`连接正常（${data.elapsed_ms} ms）。可用模型：${ids || "未返回"}`);
      }
    } catch (error) {
      notify(`连接失败：${String(error)}`, "error");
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
      notify(`试跑失败：${String(error)}`, "error");
    } finally {
      setEvaluating(false);
    }
  }

  return (
    <div className="border border-outline-variant/20 rounded-lg bg-surface-container-lowest p-6 shadow-[0_8px_24px_rgba(26,28,27,0.03)]">
      <div className="flex items-center gap-2 text-primary">
        <Brain size={15} />
        <h4 className="text-sm font-semibold text-on-surface">判断模型（TypeSafe Jev）</h4>
      </div>
      <p className="mt-1 text-xs leading-relaxed text-on-surface-variant/45">
        只做判定、不生成文本；默认关闭，不影响现有语音的接话与播报。
      </p>

      <div className="mt-5 grid gap-4">
        <JudgeField label="模型 id" hint="默认 jev-latest">
          <input
            className="h-10 w-full text-xs font-mono bg-surface-container border border-outline-variant/25 rounded-md px-3 outline-none focus:border-primary/45"
            value={model}
            disabled={loading}
            onChange={(event) => setModel(event.target.value)}
            placeholder="jev-latest"
          />
        </JudgeField>

        <JudgeField label="Endpoint" hint="官方为 api.typesafe.ai/v1；接聚合渠道时可改">
          <div className="relative h-10">
            <Server size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-on-surface-variant/35" />
            <input
              className="h-10 w-full text-xs font-mono bg-surface-container border border-outline-variant/25 rounded-md pl-9 pr-3 outline-none focus:border-primary/45"
              value={baseUrl}
              disabled={loading}
              onChange={(event) => setBaseUrl(event.target.value)}
            />
          </div>
        </JudgeField>

        <JudgeField label="API Key" hint={hasKey ? "已保存（系统安全存储）" : "未配置"}>
          <div className="flex gap-2">
            <div className="relative h-10 min-w-0 flex-1">
              <KeyRound size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-on-surface-variant/35" />
              <input
                type="password"
                className="h-10 w-full text-xs bg-surface-container border border-outline-variant/25 rounded-md pl-9 pr-3 outline-none focus:border-primary/45"
                value={keyDraft}
                onChange={(event) => setKeyDraft(event.target.value)}
                placeholder={hasKey ? "已保存，留空则不修改" : "粘贴 TypeSafe API Key"}
              />
            </div>
            <button
              type="button"
              className="h-10 px-3 rounded-md border border-outline-variant/25 text-xs text-on-surface-variant hover:bg-surface-container transition-colors disabled:opacity-50 flex items-center gap-1.5 flex-shrink-0"
              disabled={saving}
              onClick={() => void saveKey()}
            >
              <KeyRound size={13} />
              保存 Key
            </button>
          </div>
        </JudgeField>

        <label className="flex items-start gap-3 cursor-pointer">
          <input
            type="checkbox"
            checked={enabled}
            disabled={loading}
            onChange={(event) => setEnabled(event.target.checked)}
            className="mt-0.5"
          />
          <span>
            <span className="block text-xs font-medium text-on-surface">启用判断模型</span>
            <span className="mt-0.5 block text-2xs leading-relaxed text-on-surface-variant/40">
              开启后灰区句子交给判定模型判；关闭则只用规则判断。
              是否要判这句另由「接话判断」开关决定。
            </span>
          </span>
        </label>
      </div>

      {feedback && (
        <div
          className={`mt-4 flex items-center gap-2 px-3 py-2.5 rounded-md text-xs ${
            feedbackTone === "error" ? "bg-error/5 text-error" : "bg-primary/10 text-primary"
          }`}
        >
          {feedbackTone === "error" ? <CircleAlert size={13} /> : <CheckCircle2 size={13} />}
          {feedback}
        </div>
      )}

      <div className="mt-5 flex flex-wrap items-center justify-between gap-4 border-t border-outline-variant/15 pt-4">
        <p className="text-2xs leading-relaxed text-on-surface-variant/40">
          保存开关与模型无需重启；Key 需重启 AI 引擎后才能被判定服务读到。
        </p>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            className="h-10 px-3 rounded-md border border-outline-variant/25 text-xs text-on-surface-variant hover:bg-surface-container transition-colors disabled:opacity-50"
            disabled={probing || loading}
            onClick={() => void probe()}
          >
            {probing ? "测试中…" : "测试连接"}
          </button>
          <button
            type="button"
            className="h-10 px-3 rounded-md border border-outline-variant/25 text-xs text-on-surface-variant hover:bg-surface-container transition-colors disabled:opacity-50"
            disabled={restarting || loading}
            onClick={() => void restartEngine()}
          >
            {restarting ? "重启中…" : "重启 AI 引擎"}
          </button>
          <button
            type="button"
            className="h-10 min-w-[132px] px-4 rounded-md bg-primary text-on-primary text-xs font-medium hover:opacity-90 transition-opacity disabled:opacity-50 flex items-center justify-center gap-1.5 flex-shrink-0"
            disabled={saving || loading}
            onClick={() => void saveConfig()}
          >
            {saving ? <Loader2 size={13} className="animate-spin" /> : <Brain size={13} />}
            保存配置
          </button>
        </div>
      </div>

      <div className="mt-5 border-t border-outline-variant/15 pt-5">
        <div className="flex items-center gap-2">
          <Play size={13} className="text-primary/70" />
          <span className="text-xs font-medium text-on-surface">试跑</span>
          <span className="text-2xs text-on-surface-variant/40">
            用一句话看它怎么判（预设 5 个原子问题）
          </span>
        </div>
        <textarea
          className="mt-2 w-full rounded-md border border-outline-variant/25 bg-surface-container px-3 py-2 text-xs outline-none focus:border-primary/45"
          rows={2}
          value={sample}
          onChange={(event) => setSample(event.target.value)}
        />
        <button
          type="button"
          className="mt-2 h-8 px-3 rounded-md border border-outline-variant/25 text-xs text-on-surface-variant hover:bg-surface-container transition-colors disabled:opacity-50 flex items-center gap-1.5"
          disabled={evaluating}
          onClick={() => void runSample()}
        >
          {evaluating ? <Loader2 size={12} className="animate-spin" /> : <Play size={12} />}
          {evaluating ? "判定中…" : "试跑判定"}
        </button>

        {result ? (
          <div className="mt-3 rounded-md border border-outline-variant/20 bg-surface-container p-3">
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
    </div>
  );
}

function JudgeField({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <label className="block min-w-0">
      <span className="mb-1.5 flex h-5 items-center justify-between gap-3">
        <span className="text-xs font-medium text-on-surface">{label}</span>
        {hint ? <span className="truncate text-2xs text-on-surface-variant/35">{hint}</span> : null}
      </span>
      {children}
    </label>
  );
}
