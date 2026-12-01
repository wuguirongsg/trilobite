/**
 * 设置控制领域服务（S5，设计 9.1–9.4）。
 *
 * 首批只接入两组字段：
 *  - `appearance.theme` / `appearance.locale`：applyMode=immediate。人工控件仍然是
 *    点完即生效；Agent 的 stage 只写草稿，commit 时才调用原控件用的同一个 setter，
 *    所以不会出现「界面已经变了但不知道谁改的」。
 *  - `llm_profile` 的 model / reasoningEffort / maxOutputTokens / temperature /
 *    contextWindowTokens：applyMode=save。commit 之前不得声称配置已更改。
 *
 * 草稿只有这一份：设置页展示的「待应用更改」读的就是这里的 store，不另建一套
 * 工具私有表单（设计 9.2）。冲突判定同时核对草稿版本与配置基线——人工改了同
 * section 的字段后，旧草稿的 commit 以 revision_conflict 停止，不覆盖人工修改。
 *
 * 刻意不做的事：全局激活与 sidecar 重启不在本切片（首批 C 属 S6）；这里遇到
 * `activate` / `restart_required` 字段一律按未登记拒绝，宁可报 unsupported 也不
 * 假装切换成功。
 */

import { SUPPORTED_LOCALES, useI18n, type Locale } from "../i18n";
import { useThemeStore, type Theme } from "../stores/themeStore";
import { api, type LlmGenerationOptions, type ReasoningEffort } from "./tauri";

export type SettingsSection = "appearance" | "llm_profile";

/** 决定 commit 时该做什么；不是给模型解释用的标签。 */
export type ApplyMode = "immediate" | "save" | "activate" | "restart_required";

type FieldType = "enum" | "integer" | "number" | "string";

interface FieldSpec {
  key: string;
  type: FieldType;
  applyMode: ApplyMode;
  options?: readonly string[];
  min?: number;
  max?: number;
  /** 允许显式传 null 表示「清空，回到 provider 默认」。 */
  nullable?: boolean;
}

const THEMES = ["light", "dark", "cyberpunk", "glass", "system", "custom"] as const;

const EFFORTS = [
  "provider_default",
  "none",
  "auto",
  "minimal",
  "low",
  "medium",
  "high",
  "xhigh",
  "max",
] as const;

export const SECTION_FIELDS: Record<SettingsSection, readonly FieldSpec[]> = {
  appearance: [
    { key: "theme", type: "enum", applyMode: "immediate", options: THEMES },
    {
      key: "locale",
      type: "enum",
      applyMode: "immediate",
      options: SUPPORTED_LOCALES as readonly string[],
    },
  ],
  llm_profile: [
    { key: "model", type: "string", applyMode: "save" },
    { key: "reasoningEffort", type: "enum", applyMode: "save", options: EFFORTS },
    {
      key: "maxOutputTokens",
      type: "integer",
      applyMode: "save",
      min: 1,
      max: 1_000_000,
      nullable: true,
    },
    { key: "temperature", type: "number", applyMode: "save", min: 0, max: 2, nullable: true },
    {
      key: "contextWindowTokens",
      type: "integer",
      applyMode: "save",
      min: 1024,
      max: 10_000_000,
      nullable: true,
    },
  ],
};

export const SUPPORTED_SECTIONS = Object.keys(SECTION_FIELDS) as SettingsSection[];

function isSection(value: string): value is SettingsSection {
  return (SUPPORTED_SECTIONS as string[]).includes(value);
}

function specOf(section: SettingsSection, key: string): FieldSpec | undefined {
  return SECTION_FIELDS[section].find((field) => field.key === key);
}

/**
 * 配置基线指纹。
 *
 * 用当前值本身做版本，而不是自增计数器：人工在设置页改一个字段不会经过这里，
 * 自增计数器看不到那次改动，而值指纹一定能看到。S3 的会话 revision 同理。
 */
function fingerprint(values: Record<string, unknown>): string {
  return Object.keys(values)
    .sort()
    .map((key) => `${key}=${JSON.stringify(values[key] ?? null)}`)
    .join("&");
}

// ---------------------------------------------------------------- 读取

export interface SettingsSnapshot {
  section: SettingsSection;
  applyMode: ApplyMode;
  configRevision: string;
  values: Record<string, unknown>;
  draft: SettingsDraftView | null;
}

async function readValues(section: SettingsSection): Promise<Record<string, unknown>> {
  if (section === "appearance") {
    return {
      theme: useThemeStore.getState().theme,
      locale: useI18n.getState().locale,
    };
  }
  const active = await api.getActiveLlm();
  return {
    provider: active.provider,
    model: active.model,
    reasoningEffort: active.reasoning_effort,
    maxOutputTokens: active.max_output_tokens ?? null,
    temperature: active.temperature ?? null,
    contextWindowTokens: active.context_window_tokens ?? null,
  };
}

/** 只把登记过的字段算进版本：provider 是定位信息，不是可改字段。 */
function revisionOf(section: SettingsSection, values: Record<string, unknown>): string {
  const editable: Record<string, unknown> = {};
  for (const field of SECTION_FIELDS[section]) editable[field.key] = values[field.key];
  return fingerprint(editable);
}

export async function readSettings(section: string): Promise<SettingsSnapshot> {
  if (!isSection(section)) {
    throw new Error(`unsupported settings section: ${section}`);
  }
  const values = await readValues(section);
  return {
    section,
    applyMode: section === "appearance" ? "immediate" : "save",
    configRevision: revisionOf(section, values),
    values,
    draft: viewOf(drafts.get(section)),
  };
}

// ---------------------------------------------------------------- 草稿

interface Draft {
  draftId: string;
  section: SettingsSection;
  revision: number;
  baseConfigRevision: string;
  changes: Record<string, unknown>;
  updatedAt: number;
}

export interface SettingsDraftView {
  draftId: string;
  section: SettingsSection;
  revision: number;
  applyMode: ApplyMode;
  changes: Record<string, unknown>;
  updatedAt: number;
}

const drafts = new Map<SettingsSection, Draft>();
const listeners = new Set<() => void>();

function viewOf(draft: Draft | undefined): SettingsDraftView | null {
  if (!draft) return null;
  return {
    draftId: draft.draftId,
    section: draft.section,
    revision: draft.revision,
    applyMode: SECTION_FIELDS[draft.section][0]?.applyMode ?? "save",
    changes: { ...draft.changes },
    updatedAt: draft.updatedAt,
  };
}

function notify(): void {
  for (const listener of listeners) {
    try {
      listener();
    } catch {
      // 订阅方出错不能影响动作执行。
    }
  }
}

export function getSettingsDraft(section: SettingsSection): SettingsDraftView | null {
  return viewOf(drafts.get(section));
}

export function subscribeSettingsDrafts(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** 只在测试与「丢弃全部草稿」时使用。 */
export function clearSettingsDrafts(): void {
  drafts.clear();
  notify();
}

function newDraftId(section: SettingsSection): string {
  return `draft-${section}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
}

// ---------------------------------------------------------------- 校验

function validateValue(spec: FieldSpec, value: unknown): string | null {
  if (value === null) return spec.nullable ? null : `${spec.key} 不能为空`;
  switch (spec.type) {
    case "enum":
      return typeof value === "string" && (spec.options ?? []).includes(value)
        ? null
        : `${spec.key} 只接受 ${(spec.options ?? []).join(" / ")}`;
    case "string":
      return typeof value === "string" && value.trim() ? null : `${spec.key} 需要非空字符串`;
    case "integer":
    case "number": {
      if (typeof value !== "number" || !Number.isFinite(value)) {
        return `${spec.key} 需要数字`;
      }
      if (spec.type === "integer" && !Number.isInteger(value)) {
        return `${spec.key} 需要整数`;
      }
      if (spec.min !== undefined && value < spec.min) return `${spec.key} 不能小于 ${spec.min}`;
      if (spec.max !== undefined && value > spec.max) return `${spec.key} 不能大于 ${spec.max}`;
      return null;
    }
    default:
      return `${spec.key} 类型未知`;
  }
}

/**
 * 语义上存在、但本切片刻意不开放的字段。
 *
 * 和「字段名写错」分开报：模型需要知道是功能还没开（应改走人工界面），
 * 而不是自己拼错了一个词（应重新读一遍字段表）。混在一起会让它反复试。
 */
const RESERVED_KEYS: Record<string, string> = {
  activate: "激活",
  activation: "激活",
  restart: "重启",
  restartSidecar: "重启侧车",
  apiKey: "凭据",
  hostToken: "凭据",
};

function validateChanges(
  section: SettingsSection,
  changes: Record<string, unknown>,
): Record<string, string> {
  const errors: Record<string, string> = {};
  const keys = Object.keys(changes);
  if (keys.length === 0) errors["_"] = "changes 为空";
  for (const key of keys) {
    const reserved = RESERVED_KEYS[key];
    if (reserved) {
      errors[key] = `${key} 属于${reserved}范畴，本切片不开放；保存后请用户在设置页完成`;
      continue;
    }
    const spec = specOf(section, key);
    if (!spec) {
      errors[key] = `未登记的字段；${section} 首批只支持 ${SECTION_FIELDS[section]
        .map((field) => field.key)
        .join(" / ")}`;
      continue;
    }
    if (spec.applyMode === "activate" || spec.applyMode === "restart_required") {
      errors[key] = `${key} 属于激活/重启范畴，本切片不开放`;
      continue;
    }
    const message = validateValue(spec, changes[key]);
    if (message) errors[key] = message;
  }
  return errors;
}

// ---------------------------------------------------------------- 暂存

export interface StageResult {
  ok: boolean;
  section?: SettingsSection;
  draftId?: string;
  revision?: number;
  baseConfigRevision?: string;
  changes?: Record<string, unknown>;
  validation?: Record<string, string>;
  code?: "invalid_args" | "unsupported";
  summary: string;
}

export async function stageSettings(
  section: string,
  changes: Record<string, unknown>,
  draftId?: string,
): Promise<StageResult> {
  if (!isSection(section)) {
    return {
      ok: false,
      code: "unsupported",
      summary: `未登记的设置组 ${section}；首批只支持 ${SUPPORTED_SECTIONS.join(" / ")}`,
    };
  }
  const validation = validateChanges(section, changes);
  if (Object.keys(validation).length > 0) {
    return {
      ok: false,
      code: "invalid_args",
      section,
      validation,
      summary: "字段校验未通过，未写入草稿",
    };
  }
  const existing = drafts.get(section);
  if (draftId && existing && existing.draftId !== draftId) {
    return {
      ok: false,
      code: "invalid_args",
      section,
      summary: `${section} 已有另一个草稿 ${existing.draftId}；先 commit 或 discard 它`,
    };
  }
  if (draftId && !existing) {
    return {
      ok: false,
      code: "invalid_args",
      section,
      summary: `草稿 ${draftId} 已不存在（可能已被提交或丢弃）`,
    };
  }

  // 配置基线只在新草稿上锁定。向同一草稿追加字段时不重设基线，
  // 否则人工改动会被「用最新基线重新盖章」，冲突就检不出来了。
  const baseConfigRevision =
    existing?.baseConfigRevision ?? revisionOf(section, await readValues(section));
  const merged = existing ? { ...existing.changes, ...changes } : { ...changes };
  const draft: Draft = {
    draftId: existing?.draftId ?? newDraftId(section),
    section,
    revision: (existing?.revision ?? 0) + 1,
    baseConfigRevision,
    changes: merged,
    updatedAt: Date.now(),
  };
  drafts.set(section, draft);
  notify();
  return {
    ok: true,
    section,
    draftId: draft.draftId,
    revision: draft.revision,
    baseConfigRevision: draft.baseConfigRevision,
    changes: { ...draft.changes },
    summary: `已暂存 ${Object.keys(changes).join(", ")}；尚未生效`,
  };
}

export interface DiscardResult {
  ok: boolean;
  section?: SettingsSection;
  code?: "not_found" | "unsupported";
  summary: string;
}

export function discardSettings(section: string, draftId?: string): DiscardResult {
  if (!isSection(section)) {
    return { ok: false, code: "unsupported", summary: `未登记的设置组 ${section}` };
  }
  const existing = drafts.get(section);
  if (!existing) return { ok: false, code: "not_found", section, summary: "没有待应用的草稿" };
  if (draftId && existing.draftId !== draftId) {
    return {
      ok: false,
      code: "not_found",
      section,
      summary: `草稿 ${draftId} 与当前草稿 ${existing.draftId} 不一致`,
    };
  }
  drafts.delete(section);
  notify();
  return { ok: true, section, summary: "已丢弃草稿，未改动任何配置" };
}

// ---------------------------------------------------------------- 提交

export interface CommitResult {
  ok: boolean;
  section?: SettingsSection;
  code?: "ok" | "invalid_args" | "revision_conflict" | "not_found" | "internal_error";
  saved: boolean;
  applied: string[];
  failedStep?: string;
  configRevision?: string;
  changes?: Record<string, unknown>;
  summary: string;
}

async function applyChanges(
  section: SettingsSection,
  changes: Record<string, unknown>,
): Promise<{ applied: string[]; failedStep?: string }> {
  const applied: string[] = [];
  if (section === "appearance") {
    if ("theme" in changes) {
      useThemeStore.getState().setTheme(changes.theme as Theme);
      applied.push("theme");
    }
    if ("locale" in changes) {
      useI18n.getState().setLocale(changes.locale as Locale);
      applied.push("locale");
    }
    return { applied };
  }

  // llm_profile：只保存，不激活。激活需要显式意图与重启，属 S6。
  const active = await api.getActiveLlm();
  const options: LlmGenerationOptions = {
    reasoningEffort: (changes.reasoningEffort as ReasoningEffort | undefined) ?? active.reasoning_effort,
    maxOutputTokens:
      changes.maxOutputTokens === undefined
        ? active.max_output_tokens
        : (changes.maxOutputTokens as number | null) ?? undefined,
    temperature:
      changes.temperature === undefined
        ? active.temperature
        : (changes.temperature as number | null) ?? undefined,
    contextWindowTokens:
      changes.contextWindowTokens === undefined
        ? active.context_window_tokens
        : (changes.contextWindowTokens as number | null) ?? undefined,
  };
  const model = (changes.model as string | undefined) ?? active.model;
  try {
    await api.saveLlmProfile(active.provider, model, active.base_url, options);
  } catch {
    return { applied, failedStep: "save_profile" };
  }
  applied.push(...Object.keys(changes));
  return { applied };
}

export async function commitSettings(
  section: string,
  draftId: string,
  draftRevision?: number,
): Promise<CommitResult> {
  if (!isSection(section)) {
    return {
      ok: false,
      code: "invalid_args",
      saved: false,
      applied: [],
      summary: `未登记的设置组 ${section}`,
    };
  }
  const draft = drafts.get(section);
  if (!draft || draft.draftId !== draftId) {
    return {
      ok: false,
      code: "not_found",
      section,
      saved: false,
      applied: [],
      summary: `草稿 ${draftId} 不存在或已不是当前草稿`,
    };
  }
  if (draftRevision !== undefined && draftRevision !== draft.revision) {
    return {
      ok: false,
      code: "revision_conflict",
      section,
      saved: false,
      applied: [],
      summary: `草稿版本已变化（当前 ${draft.revision}）；重新读取后再提交`,
    };
  }
  const currentRevision = revisionOf(section, await readValues(section));
  if (currentRevision !== draft.baseConfigRevision) {
    return {
      ok: false,
      code: "revision_conflict",
      section,
      saved: false,
      applied: [],
      changes: { ...draft.changes },
      summary: "配置已被人工修改；草稿基线过期，未覆盖。重新 stage 后再提交",
    };
  }

  const validation = validateChanges(section, draft.changes);
  if (Object.keys(validation).length > 0) {
    return {
      ok: false,
      code: "invalid_args",
      section,
      saved: false,
      applied: [],
      summary: `字段校验未通过：${JSON.stringify(validation)}`,
    };
  }

  const { applied, failedStep } = await applyChanges(section, draft.changes);
  if (failedStep) {
    // 保存失败保留草稿：用户可以改完再试，不要求重新描述一遍。
    return {
      ok: false,
      code: "internal_error",
      section,
      saved: false,
      applied,
      failedStep,
      changes: { ...draft.changes },
      summary: `${failedStep} 失败；草稿已保留`,
    };
  }

  drafts.delete(section);
  notify();
  const configRevision = revisionOf(section, await readValues(section));
  return {
    ok: true,
    code: "ok",
    section,
    saved: true,
    applied,
    configRevision,
    changes: { ...draft.changes },
    summary:
      section === "appearance"
        ? `已即时应用 ${applied.join(", ")}`
        : `已保存 ${applied.join(", ")}；尚未激活，当前运行仍用旧配置`,
  };
}


// ---------------------------------------------------------------- 激活与重启（S6）

export interface ActivateOptions {
  /** 发起这次激活的对话轮；存在即表示「这一轮还在跑」。 */
  runId?: string;
  /** 测试注入的活动运行列表；省略则读 agentStore。 */
  activeRuns?: string[];
}

export interface ActivateResult {
  ok: boolean;
  code?: "ok" | "busy" | "unsupported" | "invalid_args" | "internal_error";
  saved: boolean;
  activated: boolean;
  restartRequired: boolean;
  runtimeReady: boolean;
  failedStep?: string;
  configRevision?: string;
  summary: string;
}

async function resolveActiveRuns(): Promise<string[]> {
  // 动态导入：只有在真的要判断「有没有别的运行」时才把 agentStore 拉进来，
  // 模块顶层不因此多一条对界面状态的依赖。
  const { useAgentStore } = await import("../stores/agentStore");
  return Object.values(useAgentStore.getState().activeRunByConversation);
}

/**
 * 全局激活并安全重启（S6，设计 9.4 / 第 10 节）。
 *
 * 三条硬约束：
 * 1. **不从当前工具调用里重启自身**。动作由某一轮对话发起时，重启会杀掉这一轮，
 *    所以带 runId 一律返回 busy，并告诉调用方改由用户在设置页完成。
 * 2. 还有别的对话在跑时不重启，返回 busy 与数量，不做「先写配置再拒绝重启」。
 * 3. 保存成功但激活/重启失败是**部分成功**：回执写清 saved=true、failedStep，
 *    调用方不得重跑整串流程（否则等于把已经生效的保存再做一遍）。
 */
export async function activateLlmProfile(
  options: ActivateOptions = {},
): Promise<ActivateResult> {
  const empty: ActivateResult = {
    ok: false,
    saved: false,
    activated: false,
    restartRequired: false,
    runtimeReady: false,
    summary: "",
  };

  if (options.runId) {
    return {
      ...empty,
      code: "busy",
      restartRequired: true,
      summary:
        "激活会重启 sidecar 并中断当前这一轮；已保存的配置保留，请用户在设置页点「激活」完成切换",
    };
  }

  const runs = options.activeRuns ?? (await resolveActiveRuns());
  if (runs.length > 0) {
    return {
      ...empty,
      code: "busy",
      restartRequired: true,
      summary: `还有 ${runs.length} 个对话在运行；等它们结束后再激活，避免中断`,
    };
  }

  // 有草稿就先按已有语义提交（保存），失败则停在这里，不进入激活。
  const draft = drafts.get("llm_profile");
  let saved = false;
  if (draft) {
    const committed = await commitSettings("llm_profile", draft.draftId, draft.revision);
    if (!committed.ok) {
      return {
        ...empty,
        code: committed.code === "revision_conflict" ? "invalid_args" : "internal_error",
        failedStep: "save",
        summary: `保存失败，未激活：${committed.summary}`,
      };
    }
    saved = true;
  }

  const active = await api.getActiveLlm();
  try {
    await api.setActiveLlm(active.provider, active.model, active.base_url, {
      reasoningEffort: active.reasoning_effort,
      maxOutputTokens: active.max_output_tokens,
      temperature: active.temperature,
      contextWindowTokens: active.context_window_tokens,
    });
  } catch {
    return {
      ...empty,
      code: "internal_error",
      saved,
      failedStep: "activate",
      configRevision: revisionOf("llm_profile", await readValues("llm_profile")),
      summary: "配置已保存但激活失败；不要重跑整串流程，先查激活接口",
    };
  }

  try {
    await api.restartSidecar();
  } catch {
    return {
      ...empty,
      code: "internal_error",
      saved,
      activated: true,
      restartRequired: true,
      failedStep: "restart",
      summary: "已保存并激活，但重启未成功；Agent 仍在用旧运行时，需人工确认",
    };
  }

  let runtimeReady = false;
  try {
    runtimeReady = await api.pingSidecar();
  } catch {
    runtimeReady = false;
  }
  const configRevision = revisionOf("llm_profile", await readValues("llm_profile"));
  return {
    ok: runtimeReady,
    code: runtimeReady ? "ok" : "internal_error",
    saved,
    activated: true,
    restartRequired: false,
    runtimeReady,
    failedStep: runtimeReady ? undefined : "health",
    configRevision,
    summary: runtimeReady
      ? "已保存、激活并重启，运行时就绪"
      : "已保存并重启，但健康检查未通过；不要重放，先查 runtime 状态",
  };
}
