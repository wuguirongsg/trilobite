/** 扁平组件表 → 渲染树，以及 JSON Pointer 取值。
 *
 * 这里只做「结构安全」：环、超深、悬空引用都不抛异常，而是记录 issue 并截断，
 * 让界面尽量渲染出来（sidecar 已在前置闸门拦过一轮，这里是渲染侧的兜底）。
 */

import type {
  A2uiComponentDef,
  A2uiSurfaceIssue,
  A2uiTreeNode,
} from "./types";

/** 与 sidecar `catalog.py` 的 LIMITS.max_depth 保持一致。 */
export const MAX_DEPTH = 20;

export interface SurfaceTree {
  root: A2uiTreeNode | null;
  issues: A2uiSurfaceIssue[];
}

/** childlist 取值：`"id"` | `{ id }` | `{ template: { componentId } }`。 */
export function childIdsFromProps(props: Record<string, unknown>): string[] {
  const raw = props.children;
  if (!Array.isArray(raw)) return [];
  const ids: string[] = [];
  for (const item of raw) {
    if (typeof item === "string" && item) {
      ids.push(item);
      continue;
    }
    if (!item || typeof item !== "object") continue;
    const record = item as Record<string, unknown>;
    if (typeof record.id === "string" && record.id) {
      ids.push(record.id);
      continue;
    }
    const template = record.template;
    if (template && typeof template === "object") {
      const componentId = (template as Record<string, unknown>).componentId;
      if (typeof componentId === "string" && componentId) ids.push(componentId);
    }
  }
  return ids;
}

export function buildSurfaceTree(
  components: A2uiComponentDef[],
  options: { maxDepth?: number } = {},
): SurfaceTree {
  const maxDepth = options.maxDepth ?? MAX_DEPTH;
  const issues: A2uiSurfaceIssue[] = [];
  const byId = new Map<string, A2uiComponentDef>();
  for (const def of components) {
    if (!byId.has(def.id)) byId.set(def.id, def);
  }

  const rootDef = byId.get("root");
  if (!rootDef) {
    return {
      root: null,
      issues: [
        ...(components.length
          ? [{ kind: "missing-root" as const, detail: "缺少根组件 root" }]
          : []),
      ],
    };
  }

  const build = (
    def: A2uiComponentDef,
    depth: number,
    trail: ReadonlySet<string>,
  ): A2uiTreeNode => {
    if (depth >= maxDepth) {
      issues.push({ kind: "depth-exceeded", detail: `超过最大深度 ${maxDepth}（${def.id}）` });
      return { def, children: [] };
    }
    const nextTrail = new Set(trail);
    nextTrail.add(def.id);
    const children: A2uiTreeNode[] = [];
    for (const childId of childIdsFromProps(def.props)) {
      if (nextTrail.has(childId)) {
        issues.push({ kind: "cycle", detail: `组件引用成环：${childId}` });
        continue;
      }
      const childDef = byId.get(childId);
      if (!childDef) {
        issues.push({ kind: "unknown-ref", detail: `引用了不存在的组件：${childId}` });
        continue;
      }
      children.push(build(childDef, depth + 1, nextTrail));
    }
    return { def, children };
  };

  return { root: build(rootDef, 0, new Set()), issues };
}

/** JSON Pointer（RFC 6901 子集：`/a/b`，支持 `~0` `~1` 转义）。 */
export function resolvePointer(
  dataModel: Record<string, unknown>,
  pointer: string,
): unknown {
  if (!pointer || pointer === "/") return dataModel;
  if (!pointer.startsWith("/")) return undefined;
  let current: unknown = dataModel;
  for (const rawSegment of pointer.slice(1).split("/")) {
    const segment = rawSegment.replace(/~1/g, "/").replace(/~0/g, "~");
    if (Array.isArray(current)) {
      const index = Number(segment);
      if (!Number.isInteger(index) || index < 0 || index >= current.length) return undefined;
      current = current[index];
      continue;
    }
    if (!current || typeof current !== "object") return undefined;
    current = (current as Record<string, unknown>)[segment];
  }
  return current;
}

/** 属性取值：字面量或 `{ path: "/x" }` 绑定。 */
export function resolveBinding(
  value: unknown,
  dataModel: Record<string, unknown>,
): string {
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  if (value && typeof value === "object") {
    const path = (value as Record<string, unknown>).path;
    if (typeof path === "string") {
      const resolved = resolvePointer(dataModel, path);
      if (resolved === undefined || resolved === null) return "";
      if (typeof resolved === "object") return JSON.stringify(resolved);
      return String(resolved);
    }
  }
  return "";
}

/** 用于报错定位等场景的短标识：只保留可读字符，避免把原始 HTML 带进 DOM。 */
export function safeLabel(value: unknown, maxLen = 60): string {
  const text = typeof value === "string" ? value : "";
  const compact = text.replace(/[<>]/g, "").trim();
  return compact.length > maxLen ? `${compact.slice(0, maxLen)}…` : compact;
}
