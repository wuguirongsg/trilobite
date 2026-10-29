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
  | "internal_error";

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
