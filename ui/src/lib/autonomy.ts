import { requestSidecarJson, resolveSidecarPort } from "./sidecar";

export type AutonomyDrive =
  | "uncertainty"
  | "contradiction"
  | "staleness"
  | "unfinished"
  | "failure"
  | "opportunity";

export interface AutonomyCandidate {
  id: string;
  event_id: string;
  drive: AutonomyDrive;
  title: string;
  reason: string;
  observation_intent: string;
  activation: number;
  expected_information_gain: number;
  created_at: number;
  status: string;
}

export interface AutonomyEvent {
  id: string;
  source: string;
  kind: string;
  summary: string;
  salience: number;
  novelty: number;
  confidence: number;
  cost: number;
  risk: number;
  dedupe_key: string;
  payload_ref: string;
  related_goal_ids: string[];
  observed_at: number;
}

export interface AutonomySnapshot {
  mode: "observe_only" | string;
  implemented: boolean;
  automatic_execution: boolean;
  drives: Record<AutonomyDrive, number>;
  candidates: AutonomyCandidate[];
  recent_events: AutonomyEvent[];
  seen_event_keys: number;
  last_updated_at: number;
}

export type AutonomyStatus = "offline" | "observing" | "candidates" | "exploring";

export interface AutonomyPresentation {
  status: AutonomyStatus;
  count: number;
}

export function deriveAutonomyPresentation(
  snapshot: AutonomySnapshot | null,
): AutonomyPresentation {
  if (!snapshot) return { status: "offline", count: 0 };
  const active = snapshot.candidates.filter((candidate) => candidate.status === "active").length;
  if (snapshot.automatic_execution && active > 0) {
    return { status: "exploring", count: active };
  }
  const proposed = snapshot.candidates.filter((candidate) => candidate.status === "proposed").length;
  if (proposed > 0) return { status: "candidates", count: proposed };
  return { status: "observing", count: 0 };
}

export function strongestDrives(
  drives: Record<AutonomyDrive, number>,
  limit = 3,
): Array<[AutonomyDrive, number]> {
  return (Object.entries(drives) as Array<[AutonomyDrive, number]>)
    .sort((left, right) => right[1] - left[1])
    .slice(0, limit);
}

export async function fetchAutonomySnapshot(): Promise<AutonomySnapshot> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<AutonomySnapshot>(port, "/autonomy/state");
}

