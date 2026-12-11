// ── Agent 面板数据类型 ─────────────────────────────────────────

import type { ConversationLlmOverride } from "../../lib/tauri";

export interface ConversationProjectBinding {
  vaultId: string;
  projectId: string;
  boundAt: number;
  bindingVersion: number;
}

export interface ProjectFocusScope {
  chapterIds: string[];
  materialIds: string[];
  contextIds: string[];
  taskIds: string[];
  scopeRevision: number;
}

export interface ConversationProjectScope {
  binding: ConversationProjectBinding | null;
  focus: ProjectFocusScope | null;
}

export interface ConvMeta {
  id: string;
  /** Host 强制的用户侧会话 namespace。历史记录缺省为 main_agent。 */
  owner?: "main_agent" | "companion";
  title: string;
  createdAt: number;
  updatedAt: number;
  titleGenerated?: boolean;
  autoTitleSource?: string;
  compressed?: boolean;
  /** 生命周期状态：缺省即活跃；`archived` 表示已归档（仍保留、仍可检索）。 */
  status?: string | null;
  archivedAt?: number | null;
  projectBinding?: ConversationProjectBinding | null;
  projectFocus?: ProjectFocusScope | null;
  /** Host locks project rebinding after a B-ledger user message is accepted. */
  companionBStarted?: boolean;
  /** 用户手写的会话备注（便利贴）。仅用户可写，不参与模型自动推理。 */
  note?: string | null;
  /** 备注最后修改时间（毫秒）。 */
  noteUpdatedAt?: number | null;
  /** 对话级模型绑定（REQ-29）。缺省 = 回落全局默认模型。 */
  llmOverride?: ConversationLlmOverride | null;
  /** 用户标星（REQ-175）。只影响左侧列表排序（标星置顶），不参与模型推理。 */
  starred?: boolean | null;
}

export interface DiffLine {
  kind: "context" | "add" | "del";
  text: string;
  old_no: number | null;
  new_no: number | null;
}

export interface DiffHunk {
  header: string;
  lines: DiffLine[];
}

export interface FileDisplay {
  path: string;
  added: number;
  removed: number;
  hunks: DiffHunk[];
  truncated: boolean;
  omitted_hunks: number;
  omitted_lines: number;
  full_cover: boolean;
  created?: boolean;
}

export interface ToolDisplay {
  files: FileDisplay[];
}

export interface ToolCall {
  name: string;
  /**
   * MCP 工具的人类可读标签：后端 `tool_start` / `tool_end` 携带的 `mcp_display`
   * （服务名 + 动作标题）。内置工具没有该字段，渲染时沿用本地化动作文案。
   */
  mcpLabel?: { server: string; title: string };
  /**
   * 后端 `tool_start` / `tool_end` 携带的调用 id（LangChain tool_call id）。
   * 同一轮并发多个同名工具时，只靠 name 无法区分结果归属；旧账本事件没有该字段。
   */
  callId?: string;
  // 2026-10-21 SNN 自主工具执行拆除后，已无任何调用方设置工具来源标记（原 `source` 字段已移除），
  // 旧数据中残留的 source 在解析时被忽略、不参与渲染；此处有意不再保留该字段。
  input: Record<string, unknown>;
  output?: string;
  /**
   * 后端 `tool_end` 给的一行可核对结论（退出码/行数/命中数/写入结果）。
   * 历史装配丢弃原始输出后，sidecar 靠它告诉模型「这一步做成了什么」；
   * 旧会话没有该字段，回放时回落为「输出已省略」。
   */
  evidence?: string;
  status: "running" | "done" | "error";
  display?: ToolDisplay;
  /**
   * 单次调用耗时（毫秒）。目前只有语音历史回放提供：主 Agent 的卡片按流式事件
   * 顺序渲染，没有逐次计时；缺省时不渲染，既有时间线外观不变。
   */
  durationMs?: number;
}

export type AnalysisClaimKind = "fact" | "inference" | "assumption" | "unknown";

export interface AnalysisClaim {
  text: string;
  kind: AnalysisClaimKind;
}

export interface AnalysisEvidence {
  text: string;
  source?: string;
}

export type AnalysisStepStatus = "pending" | "active" | "completed" | "skipped";

export interface AnalysisOutlineStep {
  id: string;
  title: string;
  purpose?: string;
  status: AnalysisStepStatus;
  summary?: string;
}

export interface AnalysisMethodSlot {
  id: string;
  label: string;
  question?: string;
}

export interface AnalysisSlotReport {
  id: string;
  status: "done" | "skipped";
  label?: string;
  note?: string;
}

export interface AnalysisOutline {
  outlineId: string;
  method: string;
  title: string;
  steps: AnalysisOutlineStep[];
  completed: number;
  total: number;
  complexity?: string | null;
}

export interface AnalysisCheckpoint {
  checkpointId: string;
  method?: string | null;
  outlineId?: string | null;
  stepId?: string | null;
  conclusion?: string;
  // 下列数组字段可能缺失：历史会话由字段集更早的版本写入（如缺 uncoveredSteps），
  // 且后端 `uncovered_steps` 为可选。消费端必须做空值容错，不能假定必然存在。
  claims?: AnalysisClaim[];
  evidence?: AnalysisEvidence[];
  objections?: string[];
  unresolvedQuestions?: string[];
  uncoveredSteps?: string[];
  // 方法槽位三态：done=已检验、skipped=已跳过（必须带判据）、未出现在 slots 里=未涉及。
  complexity?: string | null;
  judgement?: string;
  slots?: AnalysisSlotReport[];
  methodSlots?: AnalysisMethodSlot[];
}

export type StreamBlock =
  | { type: "thought"; text: string }
  | { type: "commentary"; text: string; sourceSeq?: number; expressionPending?: boolean; spokenText?: string; tone?: string }
  | { type: "tool"; tool: ToolCall }
  | { type: "plan"; planId: string; snapshot: import("../../lib/agentPlans").PlanRun }
  | { type: "analysis_outline"; snapshot: AnalysisOutline }
  | { type: "analysis"; snapshot: AnalysisCheckpoint }
  | { type: "ui_surface"; snapshot: import("../a2ui/types").A2uiSurfaceSnapshot }
  | { type: "text"; text: string }
  | { type: "reflection"; text: string; kind?: string };

export type DeepAnalysisStatus =
  | "planning"
  | "running"
  | "completed"
  | "partial"
  | "cancelled"
  | "error";

export type DeepAnalysisStageStatus = "pending" | "running" | "completed" | "error";

export interface DeepAnalysisInteraction {
  id: string;
  kind: "model" | "tool";
  status: "running" | "completed" | "error" | "cancelled";
  turn?: number;
  modelCallIndex?: number;
  toolName?: string;
  summary?: string;
  thought?: string;
  input?: Record<string, unknown>;
  output?: string;
  durationMs?: number;
  error?: string;
}

export interface DeepAnalysisStage {
  id: string;
  title: string;
  strategy?: string;
  dependsOn?: string[];
  status: DeepAnalysisStageStatus;
  summary?: string;
  evidenceRefs?: string[];
  assumptions?: string[];
  unknowns?: string[];
  error?: string;
  thought?: string;
  interactions?: DeepAnalysisInteraction[];
  lensRequirements?: Array<{ lens_id: string; hook: string; instructions: string }>;
}

export interface DeepAnalysisRun {
  runId: string;
  parentRunId?: string;
  method: string;
  methodDisplayName?: string;
  supportingLenses?: string[];
  status: DeepAnalysisStatus;
  selectionReason?: string;
  stages: DeepAnalysisStage[];
  summary?: string;
  stopReason?: string;
  error?: string;
  planningThought?: string;
  plannerModelCalls?: number;
  unresolvedQuestions?: string[];
  lensOutputs?: Record<string, unknown>;
  usage?: {
    modelCalls?: number;
    toolCalls?: number;
    elapsedSeconds?: number;
  };
}

export interface Mention {
  path: string;
  title: string;
}

export interface Attachment {
  path: string;
  name: string;
  mimeType: string;
}

export interface WorldGroundingFact {
  summary: string;
  url: string;
  topic_id?: string;
}

export interface WorldGrounding {
  offered: boolean;
  silent?: boolean;
  facts: WorldGroundingFact[];
}

export interface ProjectInstructionSource {
  path: string;
  bytes: number;
  truncated: boolean;
}

export interface ProjectInstructions {
  repoRoot: string;
  cwd: string;
  truncated: boolean;
  warnings: string[];
  sources: ProjectInstructionSource[];
}

export interface RepoCandidateCommand {
  kind: string;
  command: string;
  source: string;
}

export interface RepoStatus {
  repoRoot: string;
  vcs: {
    kind: string;
    branch: string;
    head: string;
    dirty: number;
    dirtyPaths: string[];
  };
  manifests: string[];
  candidateCommands: RepoCandidateCommand[];
  warnings: string[];
}

export interface ProjectBindingSuggestion {
  projectId: string;
  title: string;
  kind: string;
  goal: string;
  status: string;
  stage: string;
  reason: string;
  decision?: "accepted" | "rejected" | "error";
}

export interface ProjectDiscoveryOption {
  projectId: string;
  title: string;
  kind: string;
  goal: string;
  status: string;
  stage: string;
}

export interface ProjectBindingSelection {
  reason: string;
  projects: ProjectDiscoveryOption[];
  decision?: "accepted" | "rejected" | "error";
}

export interface ContextUsageCounts {
  input_tokens: number;
  output_tokens: number | null;
  total_tokens: number | null;
}

export interface ContextUsage extends ContextUsageCounts {
  source: "exact" | "estimate";
  percent?: number;
}

/**
 * prompt 构成拆解（各块之和等于估算输入）。
 * 由后端 prompt_breakdown 计算；exact 用量下 current.input_tokens 来自 provider，
 * 与拆解之和可能有差异——拆解始终是估算口径，展示时必须标注。
 */
export interface PromptBreakdown {
  system: number;
  tools: number;
  ledger: number;
  current: number;
  history: number;
}

/** 上下文窗口来源：默认值必须能被识别，不能和实测混在一起。 */
export type ContextWindowSource =
  | "manual"
  | "local"
  | "probe"
  | "catalog"
  | "builtin"
  | "default";



export interface MessageContextUsage {
  windowTokens: number | null;
  /** 窗口来源；旧版后端不带该字段时为 null。 */
  windowSource?: ContextWindowSource | null;
  current: ContextUsage;
  runTotal: Required<ContextUsageCounts>;
  /** prompt 构成拆解；旧版后端不带该字段时为 undefined。 */
  breakdown?: PromptBreakdown;
}

export interface Message {
  role: "user" | "assistant" | "plan";
  messageId?: string;
  turnId?: string;
  /** 说话者身份：单用户/单 Agent 阶段由 role 推导，为多用户/多 Agent 预留。 */
  actorId?: string;
  runId?: string;
  content: string;
  thought?: string;
  reflection?: string;
  mentions?: Mention[];
  attachments?: Attachment[];
  toolCalls?: ToolCall[];
  blocks?: StreamBlock[];
  deepAnalysis?: DeepAnalysisRun[];
  streaming?: boolean;
  createdAt?: number;
  /**
   * 回复结束时的时间戳。仅 assistant 消息在运行收口（done / 取消 / 错误 / 停止）时写入，
   * 用于把气泡上的时间显示成「回复完成」而非「回复开始」。旧数据缺省时回落到 createdAt。
   */
  completedAt?: number;
  planId?: string;
  inference?: import("../../lib/sidecar").InferenceConfigEvent;
  worldGrounding?: WorldGrounding;
  projectInstructions?: ProjectInstructions;
  repoStatus?: RepoStatus;
  projectBindingSuggestion?: ProjectBindingSuggestion;
  projectBindingSelection?: ProjectBindingSelection;
  contextUsage?: MessageContextUsage;
  /**
   * L2 提交型交互：这条 user 消息是"在界面上按了动作按钮"产生的。
   * 载荷是结构化的（见 a2ui/submit.ts 的 A2uiActionPayload）；正文只负责展示，
   * sidecar 只认这份结构化字段，模型读到的是它派生出来的投影。
   */
  uiAction?: import("../a2ui/submit").A2uiActionPayload;
}

export interface AuthRequest {
  requestId: string;
  name: string;
  detail: string;
  /** MCP 外部工具审批的附加信息；普通工具审批为空。 */
  mcp?: McpApprovalInfo;
}

export interface McpApprovalInfo {
  tier: "read" | "write" | "external";
  serverName: string;
  tool: string;
  allowSession: boolean;
  allowAlways: boolean;
}
