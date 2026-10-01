/** 解析 `render_ui` 工具返回体 → 渲染用快照。
 *
 * 只做形状收敛与容错：任何字段异常都返回 null（调用方据此不渲染界面），
 * 绝不让坏数据进入渲染树。校验本身在 sidecar 完成，这里不做二次判分。
 */

import type { A2uiComponentDef, A2uiSurfaceSnapshot } from "./types";

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}

function parseComponent(raw: unknown): A2uiComponentDef | null {
  const def = asRecord(raw);
  const id = typeof def.id === "string" ? def.id : "";
  const component = typeof def.component === "string" ? def.component : "";
  if (!id || !component) return null;
  return { id, component, props: asRecord(def.props) };
}

/** 工具输出（JSON 字符串）→ 快照；无法解析时返回 null。 */
export function parseUiSurfacePayload(output: string | undefined): A2uiSurfaceSnapshot | null {
  if (!output) return null;
  let parsed: unknown;
  try {
    parsed = JSON.parse(output);
  } catch {
    return null;
  }
  const envelope = asRecord(parsed);
  if (envelope.ok === false) return null;
  const surface = asRecord(envelope.ui_surface);
  const surfaceId = typeof surface.surface_id === "string" ? surface.surface_id : "";
  if (!surfaceId) return null;

  const components = Array.isArray(surface.components)
    ? surface.components.flatMap((item) => {
        const def = parseComponent(item);
        return def ? [def] : [];
      })
    : [];

  const revision = typeof surface.revision === "number" ? surface.revision : 0;
  const summary = typeof surface.summary === "string" ? surface.summary : "";
  const title = typeof surface.title === "string" ? surface.title : undefined;
  const catalogId = typeof surface.catalog_id === "string" ? surface.catalog_id : undefined;
  const themeId = typeof surface.theme_id === "string" ? surface.theme_id : undefined;

  return {
    surfaceId,
    revision,
    catalogId,
    themeId,
    summary,
    title,
    components,
    dataModel: asRecord(surface.data_model),
  };
}
