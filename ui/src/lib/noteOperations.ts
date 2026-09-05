import { requestSidecarJson, resolveSidecarPort } from "./sidecar";

export type NoteOperationStatus =
  | "queued" | "running" | "ready_to_apply" | "completed"
  | "failed" | "cancelled" | "conflict";

export interface NoteOperation {
  id: string;
  note_id: string;
  instruction: string;
  kind: "analyze" | "transform";
  status: NoteOperationStatus;
  total_units: number;
  completed_units: number;
  result?: string;
  error?: string;
}

export async function noteOperationRequest<T>(
  operationId: string,
  action: "get" | "cancel" | "retry" | "apply" = "get",
): Promise<T> {
  const port = await resolveSidecarPort();
  const suffix = action === "get" ? "" : `/${action}`;
  return requestSidecarJson<T>(port, `/note-operations/${encodeURIComponent(operationId)}${suffix}`, {
    method: action === "get" ? "GET" : "POST",
  });
}
