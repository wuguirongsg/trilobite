import { useEffect, useState } from "react";
import { AlertTriangle, Brain, FileText, RefreshCw, Save, User } from "lucide-react";
import {
  fetchLongTermMemoryCore,
  fetchLongTermMemoryDay,
  fetchLongTermMemoryDays,
  memoryErrorReason,
  runLongTermMemoryDigest,
  saveLongTermMemoryCore,
  type LongTermMemoryCore,
} from "../../lib/memory";

const BLOCK_META: Record<string, { label: string; hint: string; Icon: typeof Brain }> = {
  memory: {
    label: "记忆 · memory.md",
    hint: "重大决策、经验、采购的坑、客观事实。每条一句话，带具体事实。",
    Icon: FileText,
  },
  user: {
    label: "用户画像 · user.md",
    hint: "喜好、沟通风格、雷区、明确否决过的方案。",
    Icon: User,
  },
};

/**
 * 长期记忆设置（REQ-169）。
 *
 * 两层：core 两块 Markdown 随每轮对话注入上下文（有硬预算，超了不给存）；
 * 按天归档只在需要时检索，不占上下文。
 */
export function LongTermMemorySection() {
  const [core, setCore] = useState<LongTermMemoryCore | null>(null);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [days, setDays] = useState<string[]>([]);
  const [openDay, setOpenDay] = useState<string | null>(null);
  const [dayText, setDayText] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = async () => {
    try {
      const data = await fetchLongTermMemoryCore();
      setCore(data);
      setDrafts(Object.fromEntries(data.core.map((block) => [block.kind, block.text])));
      const daily = await fetchLongTermMemoryDays();
      setDays(daily.days ?? []);
      setError("");
    } catch (e) {
      setError(`加载失败：${memoryErrorReason(e)}`);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const save = async (kind: string) => {
    setBusy(`save:${kind}`);
    setError("");
    setNotice("");
    try {
      await saveLongTermMemoryCore(kind, drafts[kind] ?? "");
      setNotice("已保存，下一轮对话生效");
      await load();
    } catch (e) {
      setError(`保存失败：${memoryErrorReason(e)}；超出预算时请先整合或删除旧条目（不会自动截断）`);
    } finally {
      setBusy("");
    }
  };

  const runDigest = async () => {
    setBusy("digest");
    setError("");
    setNotice("");
    try {
      await runLongTermMemoryDigest();
      setNotice("已在后台补跑归纳，稍后刷新查看结果");
    } catch (e) {
      setError(`触发失败：${memoryErrorReason(e)}`);
    } finally {
      setBusy("");
    }
  };

  const toggleDay = async (day: string) => {
    if (openDay === day) {
      setOpenDay(null);
      setDayText("");
      return;
    }
    setOpenDay(day);
    try {
      const data = await fetchLongTermMemoryDay(day);
      setDayText(data.text);
    } catch (e) {
      setDayText(`读取失败：${memoryErrorReason(e)}`);
    }
  };

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="flex items-center gap-2 text-lg font-semibold text-on-surface">
            <Brain size={18} />
            长期记忆
          </div>
          <div className="mt-1 text-sm text-on-surface-variant">
            常驻两块 Markdown 随每轮对话注入上下文；按天归档只在需要时检索，不占上下文。
          </div>
        </div>
        <button
          type="button"
          className="flex items-center gap-1.5 rounded-md border border-outline-variant/40 px-2.5 py-1.5 text-xs text-on-surface-variant hover:bg-surface-container-high disabled:opacity-40"
          onClick={() => void runDigest()}
          disabled={busy !== ""}
        >
          <RefreshCw size={14} className={busy === "digest" ? "animate-spin" : ""} />
          补跑归纳
        </button>
      </div>

      {error && (
        <div className="flex items-start gap-2 rounded-md border border-red-200 bg-red-50 p-2.5 text-xs text-red-700">
          <AlertTriangle size={14} className="mt-0.5 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {notice && (
        <div className="rounded-md bg-surface-container-low p-2.5 text-xs text-on-surface-variant">{notice}</div>
      )}

      {(core?.core ?? []).map((block) => {
        const meta = BLOCK_META[block.kind] ?? BLOCK_META.memory;
        const Icon = meta.Icon;
        const draft = drafts[block.kind] ?? "";
        const over = draft.length > block.budget;
        return (
          <div key={block.kind} className="rounded-lg border border-outline-variant/40 p-3">
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-center gap-2 text-sm font-medium text-on-surface">
                <Icon size={14} />
                {meta.label}
              </div>
              <div className={`shrink-0 text-[11px] ${over ? "text-red-600" : "text-on-surface-variant"}`}>
                {draft.length}/{block.budget} 字符 · 约 {block.tokens} tokens
              </div>
            </div>
            <div className="mt-0.5 text-xs text-on-surface-variant/70">{meta.hint}</div>
            <textarea
              className="mt-2 h-36 w-full resize-y rounded-md border border-outline-variant/40 bg-surface-container-low p-2 font-mono text-xs leading-relaxed text-on-surface"
              value={draft}
              spellCheck={false}
              onChange={(event) => setDrafts({ ...drafts, [block.kind]: event.target.value })}
            />
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <button
                type="button"
                className="flex items-center gap-1 rounded-md border border-outline-variant/40 px-2.5 py-1.5 text-xs text-on-surface-variant hover:bg-surface-container-high disabled:opacity-40"
                onClick={() => void save(block.kind)}
                disabled={busy !== "" || over}
              >
                <Save size={14} />
                保存
              </button>
              <button
                type="button"
                className="flex items-center gap-1 rounded-md border border-outline-variant/40 px-2.5 py-1.5 text-xs text-on-surface-variant hover:bg-surface-container-high"
                onClick={() => setDrafts({ ...drafts, [block.kind]: block.text })}
              >
                还原
              </button>
              {over && <span className="text-[11px] text-red-600">超出预算，请先整合旧条目</span>}
              {!over && block.remaining <= 200 && (
                <span className="text-[11px] text-on-surface-variant">剩余 {block.remaining} 字符，接近上限</span>
              )}
            </div>
          </div>
        );
      })}

      <div className="rounded-lg border border-outline-variant/40 p-3">
        <div className="flex flex-wrap items-center gap-2 text-sm font-medium text-on-surface">
          <FileText size={14} />
          按天归档
          <span className="text-xs font-normal text-on-surface-variant">
            {days.length ? `共 ${days.length} 天` : "还没有归档"}
          </span>
        </div>
        <div className="mt-2 flex flex-wrap gap-1.5">
          {days.map((day) => (
            <button
              key={day}
              type="button"
              onClick={() => void toggleDay(day)}
              className={`rounded-md border px-2 py-1 text-[11px] ${
                openDay === day
                  ? "border-outline bg-surface-container-high text-on-surface"
                  : "border-outline-variant/40 text-on-surface-variant hover:bg-surface-container-high"
              }`}
            >
              {day}
            </button>
          ))}
        </div>
        {openDay && (
          <pre className="mt-2 max-h-72 overflow-auto whitespace-pre-wrap break-words rounded-md bg-surface-container-low p-2.5 text-xs leading-relaxed text-on-surface">
            {dayText}
          </pre>
        )}
      </div>
    </div>
  );
}
