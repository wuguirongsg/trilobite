import type { GraphData } from "@antv/g6";
import type { GraphEntity, GraphRelation, NoteGraphData } from "./knowledgeGraph";

export const ENTITY_TYPE_COLORS: Record<string, string> = {
  Person: "#4A90D9",
  Concept: "#7B68EE",
  Work: "#50C878",
  Domain: "#FF8C42",
  Term: "#DC143C",
  Event: "#FFD700",
  Other: "#A9A9A9",
};

export function entityColor(type: string): string {
  return ENTITY_TYPE_COLORS[type] ?? ENTITY_TYPE_COLORS.Other;
}

export function isEntityRelation(
  rel: GraphRelation,
  entityIds: Set<string>,
): boolean {
  return (
    rel.type !== "MENTIONS"
    && entityIds.has(rel.from_id)
    && entityIds.has(rel.to_id)
  );
}

export function filterEntityRelations(data: NoteGraphData): GraphRelation[] {
  const entityIds = new Set(data.entities.map((e) => e.id));
  return data.relations.filter((rel) => isEntityRelation(rel, entityIds));
}

export function truncateLabel(name: string, max = 18): string {
  if (name.length <= max) return name;
  return `${name.slice(0, max - 1)}…`;
}

export function noteGraphToG6Data(
  entities: GraphEntity[],
  relations: GraphRelation[],
): GraphData {
  const entityIds = new Set(entities.map((e) => e.id));
  const entityRelations = relations.filter((rel) => isEntityRelation(rel, entityIds));

  const nodes = entities.map((entity) => ({
    id: entity.id,
    data: {
      name: entity.name,
      entityType: entity.type,
      subtypeLabel: entity.subtype_label ?? "",
    },
    style: {
      labelText: truncateLabel(entity.name),
    },
  }));

  const edges = entityRelations.map((rel, index) => ({
    id: `${rel.from_id}-${rel.to_id}-${rel.type}-${index}`,
    source: rel.from_id,
    target: rel.to_id,
    data: {
      relationType: rel.type,
      confidence: rel.confidence,
    },
    style: {
      labelText: rel.type,
    },
  }));

  return { nodes, edges };
}

export interface KnowledgeGraphTheme {
  dark: boolean;
  nodeLabelFill: string;
  edgeStroke: string;
  edgeLabelFill: string;
  selectedStroke: string;
}

export function knowledgeGraphTheme(dark: boolean): KnowledgeGraphTheme {
  return {
    dark,
    nodeLabelFill: dark ? "#d8ddd9" : "#3a3f3d",
    edgeStroke: dark ? "#5a6560" : "#b8c0bc",
    edgeLabelFill: dark ? "#9aa8a2" : "#6b7570",
    selectedStroke: dark ? "#88a39b" : "#47615a",
  };
}

export type GraphCanvasVariant = "compact" | "fullscreen";

/** Wait until the container has non-zero dimensions (portal / flex layouts need this). */
export function waitForContainerSize(
  container: HTMLElement,
  maxAttempts = 20,
): Promise<{ width: number; height: number }> {
  return new Promise((resolve) => {
    let attempts = 0;
    const measure = () => {
      const width = container.clientWidth;
      const height = container.clientHeight;
      if (width > 0 && height > 0) {
        resolve({ width, height });
        return;
      }
      attempts += 1;
      if (attempts >= maxAttempts) {
        resolve({
          width: width || 320,
          height: height || 200,
        });
        return;
      }
      requestAnimationFrame(measure);
    };
    measure();
  });
}

/** Scale force layout to canvas size so fullscreen does not collapse into a clump. */
export function buildGraphLayoutOptions(
  width: number,
  height: number,
  nodeCount: number,
  hasEdges: boolean,
  variant: GraphCanvasVariant,
) {
  const minDim = Math.min(width, height);
  const padding = variant === "fullscreen" ? 48 : 16;
  const usable = Math.max(minDim - padding * 2, 120);

  if (!hasEdges) {
    return {
      type: "circular" as const,
      radius: Math.min(usable * 0.42, variant === "fullscreen" ? 80 + nodeCount * 5 : 24 + nodeCount * 4),
    };
  }

  const density = Math.max(3, Math.sqrt(nodeCount));
  const linkDistance = Math.max(
    variant === "fullscreen" ? 90 : 55,
    (usable * 0.9) / density,
  );
  const collideRadius = linkDistance * (variant === "fullscreen" ? 0.65 : 0.5);
  const repulsion = Math.max(
    variant === "fullscreen" ? 220 : 90,
    (usable * usable) / (nodeCount * 55),
  );

  return {
    type: "d3-force" as const,
    link: { distance: linkDistance, strength: 0.35 },
    manyBody: { strength: -repulsion },
    collide: { radius: collideRadius, strength: 1, iterations: 3 },
  };
}

export function graphViewportPadding(variant: GraphCanvasVariant): number {
  return variant === "fullscreen" ? 48 : 16;
}
