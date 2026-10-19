/** A2UI 远端绑定的 React 侧入口（REQ-114）。
 *
 * 抽成 hook 的理由是**取数时机**：绑定值在 props 里是声明，不是状态。
 * 组件每次重渲染都去取一遍会打爆接口；只在 source/select 真的变了才重取。
 *
 * 返回的 state 里带着 host 与 fetched_at —— 卡片必须能标注"数据从哪来、什么时候查的"，
 * 否则一个会自动变化的数字看起来就像凭空出现的。
 */

import { useEffect, useState } from "react";
import { isRemoteBinding, loadResource, resourceRows } from "./resourceBinding";
import type { ResourceState } from "./resourceBinding";

const IDLE: ResourceState = { status: "idle" };

/** 订阅一个远端绑定；字面量 / 本地绑定时保持 idle，不发任何请求。 */
function useResource(raw: unknown): { remote: boolean; state: ResourceState } {
  const remote = isRemoteBinding(raw);
  const source = remote ? raw.source : "";
  const select = remote ? raw.select : undefined;
  const [state, setState] = useState<ResourceState>(IDLE);

  useEffect(() => {
    if (!source) {
      setState(IDLE);
      return;
    }
    let cancelled = false;
    setState({ status: "loading" });
    void loadResource(source, select).then((next) => {
      // 组件已卸载或绑定已切换：丢掉这次结果，避免把旧数据写进新卡片
      if (!cancelled) setState(next);
    });
    return () => {
      cancelled = true;
    };
  }, [source, select]);

  return { remote, state };
}

/** 单值展示位（Text.text / Stat.value）。
 *
 * `localFallback` 是「不是远端绑定」时该显示的字面量——由调用方从原有解析路径算好传进来，
 * 这样本地绑定（{path}）的既有行为完全不受影响。
 */
export function useRemoteValue(
  raw: unknown,
  localFallback: string,
): { text: string; state: ResourceState } {
  const { remote, state } = useResource(raw);
  if (!remote) return { text: localFallback, state: IDLE };

  switch (state.status) {
    case "ready": {
      const value = state.value;
      if (value === undefined || value === null) return { text: "（无此字段）", state };
      if (typeof value === "string") return { text: value, state };
      if (typeof value === "number" || typeof value === "boolean") return { text: String(value), state };
      // 对象/数组塞进单值位会挤爆版面，也说不清是什么——给可读提示而不是 JSON
      return { text: "（数据结构不适用于此处）", state };
    }
    case "error":
      return { text: `取数失败：${state.message}`, state };
    case "loading":
      return { text: "载入中…", state };
    default:
      return { text: localFallback, state };
  }
}

/** 二维表展示位（DataTable.rows）。 */
export function useRemoteRows(raw: unknown): {
  rows: string[][] | null;
  state: ResourceState;
  remote: boolean;
} {
  const { remote, state } = useResource(raw);
  if (!remote) {
    return { rows: Array.isArray(raw) ? (raw as string[][]) : null, state: IDLE, remote };
  }
  if (state.status !== "ready") return { rows: null, state, remote };
  return { rows: resourceRows(state.value), state, remote };
}

/** 给卡片底部用的一行来源说明（"数据来源 × 查询时刻"）。 */
export function sourceNote(state: ResourceState): string {
  if (state.status !== "ready") return "";
  const when = state.fetchedAt ? state.fetchedAt.replace("T", " ").slice(0, 19) : "";
  const cached = state.cached ? "（缓存）" : "";
  return when ? `${state.host} · 查询于 ${when}${cached}` : state.host;
}
