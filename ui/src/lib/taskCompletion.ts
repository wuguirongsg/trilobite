/**
 * 任务卡完成合约的纯函数工具（过程模型增量 1）。
 *
 * 从 TasksTab / DevLogTab 抽出，便于单测；不含 React 依赖。
 */

export type CompletionState = "open" | "submitted" | "verified";

const COMPLETION_STATES: readonly CompletionState[] = ["open", "submitted", "verified"];

/** 归一化 completion；未知值按未提交处理（与后端只前进语义一致）。 */
export function normalizeCompletion(value: string | null | undefined): CompletionState {
  return COMPLETION_STATES.includes(value as CompletionState)
    ? (value as CompletionState)
    : "open";
}

/**
 * 把需求验收标准（自由文本）解析为逐条验收项。
 * 支持行首的 `-`、`*`、`•`、`1.`、`1)`、`[ ]`/`[x]` 前缀。
 */
export function parseAcceptanceCriteria(raw: string | null | undefined): string[] {
  const text = (raw ?? "").trim();
  if (!text) return [];
  return text
    .split(/\r?\n/)
    .map((line) => line.replace(/^\s*(?:[-*•]|\d+[.)、]|\[[ xX]\])\s*/, "").trim())
    .filter(Boolean);
}

/**
 * 列出尚未被任务清单勾选覆盖的验收项。
 * 以「已勾选清单项的文本」为覆盖依据（不区分大小写、去首尾空白）。
 */
export function uncoveredCriteria(
  acceptanceCriteria: string | null | undefined,
  checklist: { text: string; done: boolean }[],
): string[] {
  const items = parseAcceptanceCriteria(acceptanceCriteria);
  if (items.length === 0) return [];
  const checked = new Set(
    checklist
      .filter((item) => item.done)
      .map((item) => item.text.trim().toLowerCase())
      .filter(Boolean),
  );
  return items.filter((item) => !checked.has(item.toLowerCase()));
}

/**
 * 判断开发日志的引用是否可作为工作区文件打开。
 * `task:<id>` / `run:<id>` 这类带前缀的语义引用不可直接打开。
 */
export function isOpenableRef(ref: string): boolean {
  if (!ref || ref.includes(":")) return false;
  return ref.includes("/") || /\.[a-z0-9]{1,6}$/i.test(ref);
}

/* ---------- 开发日志筛选（feat-opt-devlog-run-summary-noise） ---------- */

/** 开发日志筛选态：`primary`=主要记录（默认，排除运行摘要）、`all`=全部类型、其余=精确类型。 */
export type DevLogFilterValue = "primary" | "all" | string;

export interface DevLogListParams {
  /** 精确类型（kind 等值查询）；all/primary 时为 undefined。 */
  kind?: string;
  /** 排除类型；仅 primary 时排除 run_summary。 */
  excludeKind?: string;
}

/**
 * 把 UI 筛选态映射为后端查询参数。
 * - `primary`：不限定 kind，排除 `run_summary`（降噪默认视图）
 * - `all`：不限定，不排除（字面全部）
 * - 其他：按类型精确查询（此时不叠加排除）
 */
export function devLogListParams(filter: DevLogFilterValue): DevLogListParams {
  if (filter === "all") return {};
  if (filter === "primary") return { excludeKind: "run_summary" };
  return { kind: filter };
}
