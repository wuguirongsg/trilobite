import { requestSidecarJson, resolveSidecarPort } from "./sidecar";

export interface SnnSample {
  id: string; created: number; task: string; status: string; active: boolean; run_id: string;
  actions: { name: string; args: Record<string, unknown> }[];
  review?: { reason: string; steps: number } | null;
}
export interface SnnTraining {
  id: string; sample_id: string | null; created: number; finished: number | null; status: string; reason: string;
  metrics: { new_before?: number; new_after?: number; new_total?: number; old_before?: number; old_after?: number; old_total?: number };
}
export interface SnnStatus {
  available: boolean; enabled?: boolean; snn_enabled?: boolean; trainer_ready?: boolean; generation?: number;
  neurons?: number; input_features?: number; seed_examples?: number;
  samples_total?: number; training_attempts?: number; promotions?: number; active_habits?: number;
  counts?: Record<string, number>; samples?: SnnSample[]; trainings?: SnnTraining[]; can_rollback?: boolean;
  collection_attempts?: number; collection_skipped?: number;
  collections?: { run_id: string; created: number; updated: number; status: string; reason: string; tool: string }[];
  review_counts?: Record<string, number>;
  reviews?: { run_id: string; created: number; finished: number | null; status: string; reason: string;
    assessment: { reason: string; steps: number } | null }[];
  evidence_reviews?: { run_id: string; created: number; status: string; total: number; kept: number;
    decisions: { id: string; useful: boolean; reason: string }[] }[];
  feedback_ready?: boolean; held_scenarios?: number;
  feedback_counts?: Record<string, number>;
  feedback?: { run_id: string; created: number; status: string; active: boolean; training_id: string | null;
    decisions: { id: string; reward: number; reason: string }[] }[];
}
export async function fetchSnnStatus(): Promise<SnnStatus> {
  return requestSidecarJson(await resolveSidecarPort(), "/snn/status");
}
export async function setSnnLearning(enabled: boolean): Promise<SnnStatus> {
  return requestSidecarJson(await resolveSidecarPort(), "/snn/learning", { method: "POST", body: { enabled } });
}
export async function setSnnEnabled(enabled: boolean): Promise<SnnStatus> {
  return requestSidecarJson(await resolveSidecarPort(), "/snn/enabled", { method: "POST", body: { enabled } });
}
export async function rollbackSnn(): Promise<SnnStatus> {
  return requestSidecarJson(await resolveSidecarPort(), "/snn/rollback", { method: "POST", body: {} });
}
