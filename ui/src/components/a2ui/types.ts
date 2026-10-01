/** A2UI surface 的渲染侧类型。
 *
 * 契约来源是 sidecar 的 `tlb_agent/a2ui/catalog.py` + `validator.py`：
 * `render_ui` 工具的返回体经 run 账本（tool_end）回放，形状必须与那里保持一致。
 */

export interface A2uiComponentDef {
  id: string;
  component: string;
  props: Record<string, unknown>;
}

export interface A2uiSurfaceSnapshot {
  surfaceId: string;
  revision: number;
  catalogId?: string;
  themeId?: string;
  summary: string;
  title?: string;
  components: A2uiComponentDef[];
  dataModel: Record<string, unknown>;
}

export interface A2uiTreeNode {
  def: A2uiComponentDef;
  children: A2uiTreeNode[];
}

export type A2uiSurfaceIssueKind = "missing-root" | "unknown-ref" | "depth-exceeded" | "cycle";

export interface A2uiSurfaceIssue {
  kind: A2uiSurfaceIssueKind;
  detail: string;
}
