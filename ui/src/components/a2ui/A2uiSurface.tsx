/** A2UI surface 渲染器：扁平组件表 → 界面。
 *
 * 永不白屏：组件缺失、树不完整、引用了不存在的节点时，都渲染可见的降级占位，
 * 并在折叠区说明降级原因（便于模型与用户对齐"哪里没画出来"）。
 */

import { Fragment, useMemo } from "react";
import type { ReactNode } from "react";
import { A2UI_COMPONENTS } from "./catalog";
import { buildSurfaceTree, safeLabel } from "./surfaceModel";
import type { A2uiComponentDef, A2uiSurfaceSnapshot, A2uiTreeNode } from "./types";

function UnsupportedComponent({ def }: { def: A2uiComponentDef }): ReactNode {
  return (
    <div className="rounded-md border border-dashed border-outline-variant px-3 py-2 text-[11px] leading-relaxed text-on-surface-variant">
      此界面包含当前版本不支持的元素：
      <span className="font-medium"> {safeLabel(def.component) || "未命名组件"}</span>
      <span className="text-on-surface-variant/60">（id: {safeLabel(def.id)}）</span>
    </div>
  );
}

/** 收集树里当前版本不认识的组件（占位卡片已渲染，这里只做汇总展示）。 */
function collectUnsupportedLabels(node: A2uiTreeNode | null, acc: string[] = []): string[] {
  if (!node) return acc;
  if (!A2UI_COMPONENTS[node.def.component]) {
    acc.push(
      `unsupported：${safeLabel(node.def.component, 40)}（id: ${safeLabel(node.def.id, 40)}）`,
    );
  }
  for (const child of node.children) collectUnsupportedLabels(child, acc);
  return acc;
}

export function A2uiSurfaceCard({ snapshot }: { snapshot: A2uiSurfaceSnapshot }): ReactNode {
  const tree = useMemo(() => buildSurfaceTree(snapshot.components), [snapshot.components]);
  const ctx = useMemo(() => ({ dataModel: snapshot.dataModel }), [snapshot.dataModel]);

  const renderNode = (node: A2uiTreeNode): ReactNode => {
    const Renderer = A2UI_COMPONENTS[node.def.component];
    const childNodes = node.children.map((child) => (
      <Fragment key={child.def.id}>{renderNode(child)}</Fragment>
    ));
    if (!Renderer) return <UnsupportedComponent def={node.def} />;
    return (
      <Renderer
        id={node.def.id}
        component={node.def.component}
        props={node.def.props}
        childNodes={childNodes}
        ctx={ctx}
      />
    );
  };

  const summary = safeLabel(snapshot.summary, 120);
  // 结构性降级（缺引用/环/超深）与「组件不认识」汇总到一处，便于模型与用户对齐哪里没画出来
  const degradations: string[] = [
    ...tree.issues.map((issue) => `${issue.kind}：${safeLabel(issue.detail, 80)}`),
    ...collectUnsupportedLabels(tree.root),
  ];

  return (
    <section
      className="flex flex-col gap-2 rounded-lg border border-outline-variant/50 bg-surface-container-lowest p-3"
      data-a2ui-surface={snapshot.surfaceId}
      data-a2ui-revision={snapshot.revision}
      data-a2ui-theme={snapshot.themeId ?? "neutral"}
      aria-label="生成的界面"
    >
      {summary ? (
        <p className="text-[11px] leading-relaxed text-on-surface-variant" aria-label="界面摘要">
          {summary}
        </p>
      ) : null}

      {tree.root ? (
        <div className="flex flex-col gap-2">{renderNode(tree.root)}</div>
      ) : (
        <div className="rounded-md border border-dashed border-outline-variant px-3 py-2 text-[11px] text-on-surface-variant">
          界面数据不完整，未能渲染（缺少根组件 root）。
        </div>
      )}

      {degradations.length > 0 ? (
        <details className="rounded-md border border-outline-variant/60 px-2.5 py-1.5">
          <summary className="cursor-pointer text-[11px] text-on-surface-variant">
            已降级渲染（{degradations.length} 项）
          </summary>
          <ul className="mt-1 flex flex-col gap-0.5 text-[11px] text-on-surface-variant/80">
            {degradations.slice(0, 8).map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </details>
      ) : null}
    </section>
  );
}
