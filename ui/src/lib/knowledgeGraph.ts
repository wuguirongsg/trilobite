// Knowledge graph API client — calls Python sidecar /graph/* endpoints.

import { parseSse, postSidecar, requestSidecarJson, resolveSidecarPort, type SseEvent } from "./sidecar";

// ── Types ──────────────────────────────────────────────────────────────────────

export type EntityType = "Person" | "Concept" | "Work" | "Domain" | "Term" | "Event" | "Other";

export interface GraphEntity {
  id: string;
  name: string;
  type: EntityType;
  subtype_label?: string;
  source_quote?: string;
}

export interface GraphRelation {
  from_id: string;
  to_id: string;
  type: string;
  confidence: number;
  evidence?: string;
}

export interface NoteGraphData {
  entities: GraphEntity[];
  relations: GraphRelation[];
}

export type GraphGenerationStatus = "none" | "extracting" | "generated" | "expired" | "error";

export interface ExtractGraphInput {
  note_id: string;
  title: string;
  content: string;
  generation_focus?: string;
}

// ── API functions ──────────────────────────────────────────────────────────────

/** Trigger entity extraction for a note. Returns SSE event stream. */
export async function* extractNoteGraph(
  input: ExtractGraphInput,
): AsyncGenerator<SseEvent> {
  const port = await resolveSidecarPort();
  const response = await postSidecar(port, "/graph/extract", input);
  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`;
    try {
      const payload = await response.json();
      if (typeof payload?.detail === "string") detail = payload.detail;
    } catch { /* keep HTTP status fallback */ }
    throw new Error(detail);
  }
  yield* parseSse(response);
}

/** Fetch the existing graph data for a note. */
export async function getNoteGraph(noteId: string): Promise<NoteGraphData> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<NoteGraphData>(port, `/graph/note/${encodeURIComponent(noteId)}`);
}

// ── Entity description ─────────────────────────────────────────────────────────

export interface EntityNeighborInput {
  name: string;
  type: string;
  relation: string;
  direction: "outgoing" | "incoming";
}

export interface EntityDescribeRequest {
  note_id: string;
  entity_name: string;
  entity_type: string;
  subtype_label?: string;
  neighbors: EntityNeighborInput[];
}

export interface RelationNarrative {
  from_name: string;
  relation: string;
  to_name: string;
  description: string;
}

export interface EntityDescribeResponse {
  entity_description: string;
  relations: RelationNarrative[];
}

/** Ask the LLM to describe an entity and its relationships in natural language. */
export async function describeEntity(
  input: EntityDescribeRequest,
): Promise<EntityDescribeResponse> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<EntityDescribeResponse>(port, "/graph/entity/describe", {
    method: "POST",
    body: input,
  });
}
