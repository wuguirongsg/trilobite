/** A2UI 远端只读数据绑定（REQ-114）：把 `{source, select}` 解析成可渲染的值。
 *
 * 为什么取数要经 sidecar 而不是前端直连公网：
 * 网段黑名单、TTL 缓存、来源回填这三件事已经在 `tools/datasource.py` 里做对了，
 * 前端再写一份必然是两份会各自漂移的判定，而漂移的方向通常是其中一份被放宽。
 *
 * 三条纪律（与 L1 local 动作同源）：
 * 1. **不发起 run**：取数只走普通 HTTP，不产生会话消息，不进模型上下文、不花 token。
 * 2. **同源同参只打一次**：一张卡片里多个节点引用同一 URL 时合并成一个请求；
 *    结果按 `source` 缓存，卡片重渲染不重复打接口。
 * 3. **失败要可读**：被拒（内网地址 / 非 http(s) / 上游报错）显示原因，不白屏、不静默空值。
 */

import { requestSidecarJson, resolveSidecarPort } from "../../lib/sidecar";

/** 一个远端绑定的解析结果。 */
export type ResourceState =
  | { status: "idle" }
  | { status: "loading" }
  | { status: "ready"; value: unknown; host: string; fetchedAt: string; cached: boolean }
  | { status: "error"; message: string };

interface ResourcePayload {
  source: { url: string; host: string };
  fetched_at: string;
  cached: boolean;
  age_seconds: number;
  ttl_seconds: number;
  data: unknown;
}

/** 卡片内共享的取数缓存：键是 URL，值是已解析载荷。
 *
 * 放在模块级而不是组件内：A2UI 卡片会被重渲染（dataModel 变化、主题切换），
 * 组件级缓存每次都从零开始，等于每次重渲染都打一遍接口。
 * 生命周期与页面一致——真实的 TTL 由 sidecar 侧掌握，这里只避免同一瞬间的重复请求。
 */
const payloadCache = new Map<string, { at: number; payload: ResourcePayload }>();
const inflight = new Map<string, Promise<ResourcePayload>>();

/** 前端侧的"别重复打"窗口：远小于 sidecar 的 TTL，只用于合并同一批渲染。 */
const CLIENT_DEDUPE_MS = 5_000;

/** 清空缓存（仅测试用；生产路径不应调用）。 */
export function resetResourceCacheForTests(): void {
  payloadCache.clear();
  inflight.clear();
}

async function fetchPayload(source: string): Promise<ResourcePayload> {
  const hit = payloadCache.get(source);
  if (hit && Date.now() - hit.at < CLIENT_DEDUPE_MS) return hit.payload;

  const pending = inflight.get(source);
  if (pending) return pending;

  const task = (async () => {
    const port = await resolveSidecarPort();
    const payload = await requestSidecarJson<ResourcePayload>(
      port,
      `/a2ui/resource?url=${encodeURIComponent(source)}`,
    );
    payloadCache.set(source, { at: Date.now(), payload });
    return payload;
  })();

  inflight.set(source, task);
  try {
    return await task;
  } finally {
    inflight.delete(source);
  }
}

/** JSON Pointer（RFC 6901 子集），与 surfaceModel.resolvePointer 同语义。
 *
 * 这里刻意不 import 它：那个函数工作在 dataModel（`Record<string, unknown>`）上，
 * 而远端数据可能是数组或标量，类型不匹配会让调用方到处做断言。行为一致性由单测钉住。
 */
export function selectFrom(data: unknown, pointer: string | undefined): unknown {
  if (!pointer || pointer === "/") return data;
  if (!pointer.startsWith("/")) return undefined;
  let current: unknown = data;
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

/** 取一个远端绑定并选出目标值。失败时返回可读错误，不抛异常。 */
export async function loadResource(source: string, select?: string): Promise<ResourceState> {
  try {
    const payload = await fetchPayload(source);
    return {
      status: "ready",
      value: selectFrom(payload.data, select),
      host: payload.source.host || "未知来源",
      fetchedAt: payload.fetched_at,
      cached: payload.cached,
    };
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    return { status: "error", message };
  }
}

/** 把任意远端值渲染成一段文本（Stat/Text 用）。 */
export function resourceText(value: unknown, maxLen = 40): string {
  if (value === undefined || value === null) return "";
  if (typeof value === "string") return value.length > maxLen ? `${value.slice(0, maxLen)}…` : value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  // 对象/数组不该硬塞进单值展示位：显示成 JSON 会挤爆版面，也说不清是什么。
  return "（数据结构不适用于此处）";
}

/** 把远端值渲染成二维表（DataTable 用）；形状不符时返回 null 让调用方给出可读说明。 */
export function resourceRows(value: unknown): string[][] | null {
  if (!Array.isArray(value)) return null;
  const rows: string[][] = [];
  for (const item of value) {
    if (Array.isArray(item)) {
      rows.push(item.map((cell) => (cell === null || cell === undefined ? "" : String(cell))));
    } else if (item && typeof item === "object") {
      // 对象数组是最常见的接口形态：按对象自身键序取值（不做排序，保持接口顺序）。
      rows.push(Object.values(item as Record<string, unknown>).map((cell) =>
        cell === null || cell === undefined ? "" : String(cell),
      ));
    } else {
      rows.push([item === null || item === undefined ? "" : String(item)]);
    }
  }
  return rows;
}

/** 判断一个属性值是不是远端绑定。 */
export function isRemoteBinding(value: unknown): value is { source: string; select?: string } {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const record = value as Record<string, unknown>;
  return typeof record.source === "string" && record.source.length > 0;
}
