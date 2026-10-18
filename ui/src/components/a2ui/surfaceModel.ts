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

export interface SurfaceTreeOptions {
  maxDepth?: number;
  /** REQ-112：求值 `visible` 用。不给时视为全部可见。 */
  dataModel?: Record<string, unknown>;
}

/** REQ-112：`visible` 只做真值判断，不做比较、不做表达式。
 *
 * 缺省（没有这个字段）视为可见；提供了但求值为假，则整棵子树不渲染。
 * 刻意不扩成 `{ path, equals }`：一旦允许比较，就会有人要求 gt / in / 函数调用，
 * A2UI 随之变成小脚本语言，validator、lint 与提示词的确定性都要跟着让步。
 * 需要「按选中显示不同内容」时用 Tabs，它天生就是干这个的。
 */
export function isVisible(
  def: A2uiComponentDef,
  dataModel: Record<string, unknown> = {},
): boolean {
  const raw = def.props.visible;
  if (raw === undefined) return true;
  let value: unknown = raw;
  if (raw && typeof raw === "object") {
    const path = (raw as Record<string, unknown>).path;
    if (typeof path !== "string") return true;
    value = resolvePointer(dataModel, path);
  }
  return Boolean(value);
}

export function buildSurfaceTree(
  components: A2uiComponentDef[],
  options: SurfaceTreeOptions = {},
): SurfaceTree {
  const maxDepth = options.maxDepth ?? MAX_DEPTH;
  const dataModel = options.dataModel ?? {};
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
      // REQ-112：visible 为假时整棵子树不建。判断放在建树阶段而非渲染阶段，
      // 渲染层就完全不必知道"条件渲染"这回事；隐藏节点也不会被误报成悬空引用。
      if (!isVisible(childDef, dataModel)) continue;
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



/** L1 本地交互（REQ-106）：把一个 local 动作作用到 dataModel 上，返回**新的** dataModel。
 *
 * 契约来自 sidecar `a2ui/action.py` 的 `check_local_action`：op 只有 set / toggle / add，
 * path 是 JSON Pointer，value 是标量。这里做的是**纯内存变换**——不联网、不调用任何工具，
 * 因此不构成授权旁路；调用方（surface）只需把返回值写回本地状态。
 *
 * 边界：沿路径逐层复制（不改原对象），中间层不是对象时替换成空对象，避免把 "/a/b"
 * 写进一个字符串导致运行时报错；op 不认识时原样返回，不抛异常、不产生半成品状态。
 */
export function applyLocalOp(
  dataModel: Record<string, unknown>,
  op: string,
  pointer: string,
  value?: unknown,
): Record<string, unknown> {
  if (!pointer || !pointer.startsWith("/")) return dataModel;
  if (op !== "set" && op !== "toggle" && op !== "add") return dataModel;
  const segments = pointer
    .slice(1)
    .split("/")
    .map((segment) => segment.replace(/~1/g, "/").replace(/~0/g, "~"));
  const root: Record<string, unknown> = { ...dataModel };
  let cursor: Record<string, unknown> = root;
  for (let index = 0; index < segments.length - 1; index += 1) {
    const key = segments[index]!;
    const next = cursor[key];
    cursor[key] =
      next && typeof next === "object" && !Array.isArray(next)
        ? { ...(next as Record<string, unknown>) }
        : {};
    cursor = cursor[key] as Record<string, unknown>;
  }
  const leaf = segments[segments.length - 1]!;
  if (op === "set") cursor[leaf] = value;
  else if (op === "toggle") cursor[leaf] = !cursor[leaf];
  else cursor[leaf] = (typeof cursor[leaf] === "number" ? (cursor[leaf] as number) : 0)
    + (typeof value === "number" ? value : 0);
  return root;
}
