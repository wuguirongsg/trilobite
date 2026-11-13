export type AppActionOrigin =
  | "user_delegated"
  | "agent"
  | "system";

export type VisibilityPolicy = "silent" | "suggest" | "foreground";

export type ActionStatus =
  | "accepted"
  | "completed"
  | "rejected"
  | "needs_user"
  | "expired"
  | "failed";

export type ReceiptCode =
  | "ok"
  | "policy_denied"
  | "invalid_args"
  | "stale_context"
  | "dirty_document"
  | "not_found"
  | "user_confirmation_required"
  | "timeout"
  | "internal_error"
  // 以下只由 v2 动作或协议入口产生；v1 动作继续使用上面九种。
  | "unsupported"
  | "not_ready"
  | "revision_conflict"
  | "busy"
  | "user_interrupted"
  | "partial_failure";

export interface AppAction {
  schemaVersion: 1;
  id: string;
  actionType: string;
  args: Record<string, unknown>;
  origin: AppActionOrigin;
  reason: string;
  sessionId?: string;
  runId?: string;
  parentRunId?: string;
  goalId?: string;
  projectId?: string;
  idempotencyKey: string;
  visibility: VisibilityPolicy;
  createdAt: string;
  expiresAt: string;
  /** v2 的动作目标；v1 动作没有这两个字段。 */
  target?: ActionTarget;
  preconditions?: ActionPreconditions;
}

/** v2 显式目标：项目只在 target.projectId 表达，顶层不再重复。 */
export interface ActionTarget {
  uiInstanceId: string;
  projectId?: string;
  documentId?: string;
  conversationId?: string;
  settingsSection?: string;
}

export interface ActionPreconditions {
  revision?: number;
  draftRevision?: number;
  selectionRevision?: number;
  configRevision?: string;
}

/** v2 与 v1 只差 target/preconditions，身份与 TTL 语义相同。 */
export interface AppActionV2
  extends Omit<AppAction, "schemaVersion" | "projectId"> {
  schemaVersion: 2;
  target: ActionTarget;
  preconditions?: ActionPreconditions;
}

export interface AppActionReceipt {
  actionId: string;
  status: ActionStatus;
  code: ReceiptCode;
  summary: string;
  result?: Record<string, unknown>;
  executedAt?: string;
  auditEventId: string;
}

export interface AppStateSnapshot {
  schemaVersion: number;
  capturedAt: string;
  activeProject: { id: string; title: string };
  runtime: { hostOnline: boolean; sidecarOnline: boolean };
  ui: {
    bridgeConnected: boolean;
    view: string | null;
    currentFile: string | null;
    workspaceProjectId?: string | null;
    pendingUnsavedDecision: boolean | null;
    settingsTab: string | null;
  };
  supportedActions: string[];
}

const ACTION_KEYS = new Set([
  "schemaVersion",
  "id",
  "actionType",
  "args",
  "origin",
  "reason",
  "sessionId",
  "runId",
  "parentRunId",
  "goalId",
  "projectId",
  "idempotencyKey",
  "visibility",
  "createdAt",
  "expiresAt",
]);

/** v2 允许 target/preconditions，但顶层不再接受 projectId，避免双真源。 */
const ACTION_V2_KEYS = new Set(
  [...ACTION_KEYS]
    .filter((key) => key !== "projectId")
    .concat(["target", "preconditions"]),
);

const RECEIPT_KEYS = new Set([
  "actionId",
  "status",
  "code",
  "summary",
  "result",
  "executedAt",
  "auditEventId",
]);

const SNAPSHOT_KEYS = new Set([
  "schemaVersion",
  "capturedAt",
  "activeProject",
  "runtime",
  "ui",
  "supportedActions",
]);

function asRecord(value: unknown, label: string): Record<string, unknown> {
  if (value == null || typeof value !== "object" || Array.isArray(value)) {
    throw new Error(`${label} must be an object`);
  }
  return value as Record<string, unknown>;
}

function rejectUnknownFields(
  value: Record<string, unknown>,
  allowed: Set<string>,
): void {
  for (const key of Object.keys(value)) {
    if (!allowed.has(key)) {
      throw new Error(`unknown field: ${key}`);
    }
  }
}

export function parseAppAction(value: unknown): AppAction {
  const record = asRecord(value, "AppAction");
  const version = record.schemaVersion;
  if (version === 2) {
    rejectUnknownFields(record, ACTION_V2_KEYS);
    const target = asRecord(
      record.target,
      "AppAction.target",
    ) as unknown as ActionTarget;
    // 投影成统一形状：执行侧只读 projectId/target，不再关心版本分支。
    return {
      ...(record as unknown as AppActionV2),
      projectId: target.projectId,
      target,
      preconditions: record.preconditions as ActionPreconditions | undefined,
    } as unknown as AppAction;
  }
  if (version !== undefined && version !== 1) {
    throw new Error(`unsupported schemaVersion: ${String(version)}`);
  }
  rejectUnknownFields(record, ACTION_KEYS);
  return record as unknown as AppAction;
}

export function parseAppActionReceipt(value: unknown): AppActionReceipt {
  const record = asRecord(value, "AppActionReceipt");
  rejectUnknownFields(record, RECEIPT_KEYS);
  return record as unknown as AppActionReceipt;
}

export function parseAppStateSnapshot(value: unknown): AppStateSnapshot {
  const record = asRecord(value, "AppStateSnapshot");
  rejectUnknownFields(record, SNAPSHOT_KEYS);
  return record as unknown as AppStateSnapshot;
}

export function isTerminalReceipt(receipt: AppActionReceipt): boolean {
  return receipt.status !== "accepted";
}
