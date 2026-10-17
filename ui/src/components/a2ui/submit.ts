/** L2 提交型交互：把界面上的按钮点击变成一次结构化提交。
 *
 * 下面三条字符串约定**必须与 sidecar 严格一致**（`tlb_agent/a2ui/action.py` 与
 * `a2ui/submission.py`）。不一致的后果不是崩溃，而是所有提交都被 sidecar 判为
 * "幂等标识与内容不一致"而拒绝——所以 submit.test.ts 用字面量把约定钉住。
 *
 * ① 幂等键是**确定性**的：`surfaceId:componentId:revision:actionName`。不能掺随机量，
 *    否则两次点击得到两个不同的键，"双击只执行一次"必然失效。
 * ② 提交回合的 turnId 由幂等键派生（`ui_action:<key>`），直接复用既有的 turn_id 准入去重
 *    （core/chat_admission 命中同一 (conversation_id, turn_id) 时返回原 run）——
 *    前端因此不需要自己写去重逻辑。
 * ③ 载荷只走结构化字段：模型读到的是 sidecar 从这些字段派生出来的投影，
 *    客户端正文不参与模型输入。
 */

import { create } from "zustand";
import type { Message, StreamBlock } from "../agent/types";

/** 与 sidecar `a2ui/submission.py` 的 TURN_ID_PREFIX 一致。 */
export const UI_ACTION_TURN_PREFIX = "ui_action:";

/** 表单字段值的字符上限（`Form` 里 `TextField` 输入框的 maxLength）。
 *
 * 必须与 sidecar `tlb_agent/a2ui/action.py` 的 `MAX_CONTEXT_VALUE_LEN` 一致：
 * 提交期 `check_context` 按它拒绝过长字段，前端不钉住上限，用户就能打出
 * "必然被拒"的长度——而错误发生在提交之后，用户看不出为什么。
 */
export const A2UI_FORM_VALUE_MAX_CHARS = 200;

/** 随 ChatMessage.uiAction 一起入库、并随请求下发给 sidecar 的结构化载荷。 */
export interface A2uiActionPayload {
  surfaceId: string;
  componentId: string;
  revision: number;
  action: { name: string; context: Record<string, unknown> };
  idempotencyKey: string;
}

/** 按钮点击时上报给宿主的意图；宿主据此构造载荷并发起一轮 run。 */
export interface A2uiSubmitRequest {
  surfaceId: string;
  componentId: string;
  revision: number;
  actionName: string;
  context: Record<string, unknown>;
}

export function buildIdempotencyKey(
  surfaceId: string,
  componentId: string,
  revision: number,
  actionName: string,
): string {
  return `${surfaceId}:${componentId}:${revision}:${actionName}`;
}

export function submissionTurnId(idempotencyKey: string): string {
  return `${UI_ACTION_TURN_PREFIX}${idempotencyKey}`;
}

export function buildActionPayload(request: A2uiSubmitRequest): A2uiActionPayload {
  return {
    surfaceId: request.surfaceId,
    componentId: request.componentId,
    revision: request.revision,
    action: { name: request.actionName, context: request.context },
    idempotencyKey: buildIdempotencyKey(
      request.surfaceId,
      request.componentId,
      request.revision,
      request.actionName,
    ),
  };
}

/** 本对话里每个 surface 出现过的最新修订。
 *
 * 旧消息里的界面卡片不会被后续更新就地替换（每条消息各自持有自己的快照），
 * 所以"用户点的这张卡片是不是最新版"只能靠扫描整个对话判断。
 */
export function latestSurfaceRevisions(
  messages: Array<{ blocks?: StreamBlock[] }>,
): Record<string, number> {
  const latest: Record<string, number> = {};
  for (const message of messages) {
    for (const block of message.blocks ?? []) {
      if (block.type !== "ui_surface") continue;
      const { surfaceId, revision } = block.snapshot;
      latest[surfaceId] = Math.max(latest[surfaceId] ?? revision, revision);
    }
  }
  return latest;
}

/** 这张卡片是否已被后续更新取代（过期按钮不该还能点）。
 *
 * 没见过该 surface 时**不算过期**：前端只做尽力而为的预检，最终由 sidecar 定夺。
 */
export function isSnapshotStale(
  surfaceId: string,
  revision: number,
  latestRevisions: Record<string, number>,
): boolean {
  const latest = latestRevisions[surfaceId];
  return latest !== undefined && latest > revision;
}

/** 本对话里已经提交过的动作（幂等键集合）。
 *
 * 记录消息本身就在会话里，所以"这颗按钮点过没有"可以直接从历史派生：
 * 不需要额外的 UI 状态，重渲染、重开对话都不会丢。
 */
export function submittedActionKeys(
  messages: Array<{ uiAction?: A2uiActionPayload }>,
): Set<string> {
  const keys = new Set<string>();
  for (const message of messages) {
    const key = message.uiAction?.idempotencyKey;
    if (typeof key === "string" && key) keys.add(key);
  }
  return keys;
}

/** 记录消息的展示正文：**只用于界面展示**，不参与模型输入。
 *
 * sidecar 对带 uiAction 的消息只认结构化字段（投影由它派生），所以这里写什么
 * 都不影响模型读到的东西；第 5 步会把它换成结构化卡片。
 */
export function submissionLabel(actionName: string): string {
  return `（界面提交）动作：${actionName}`;
}

/** 把一次按钮提交变成会话里的一条记录消息。
 *
 * turnId 由幂等键派生，是"双击只执行一次"的关键：`startChatRun` 直接用
 * `userMessage.turnId` 当 turn_id，服务端 chat_admission 按
 * (conversation_id, turn_id) 去重并返回原 run——前端因此不必另写去重逻辑。
 */
export function buildSubmissionMessage(
  request: A2uiSubmitRequest,
  options: { messageId: string; createdAt?: number },
): Message {
  const payload = buildActionPayload(request);
  return {
    role: "user",
    messageId: options.messageId,
    turnId: submissionTurnId(payload.idempotencyKey),
    content: submissionLabel(payload.action.name),
    createdAt: options.createdAt ?? Date.now(),
    uiAction: payload,
  };
}

interface SurfaceActionState {
  /** 宿主（AgentPanel）注册的提交通道；未注册（独立预览、测试）时按钮保持禁用。 */
  submit: ((request: A2uiSubmitRequest) => void | Promise<void>) | null;
  latestRevisions: Record<string, number>;
  /** 已提交过的幂等键：命中即视为"已提交"，按钮保持禁用（不指望模型一定重画界面）。 */
  submittedKeys: Set<string>;
  setSubmit: (submit: SurfaceActionState["submit"]) => void;
  setLatestRevisions: (latestRevisions: Record<string, number>) => void;
  setSubmittedKeys: (submittedKeys: Set<string>) => void;
}

export const useSurfaceActionStore = create<SurfaceActionState>((set) => ({
  submit: null,
  latestRevisions: {},
  submittedKeys: new Set<string>(),
  setSubmit: (submit) => set({ submit }),
  setLatestRevisions: (latestRevisions) => set({ latestRevisions }),
  setSubmittedKeys: (submittedKeys) => set({ submittedKeys }),
}));
