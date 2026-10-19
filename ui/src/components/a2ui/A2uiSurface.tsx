/** A2UI surface 渲染器：扁平组件表 → 界面。
 *
 * 永不白屏：组件缺失、树不完整、引用了不存在的节点时，都渲染可见的降级占位，
 * 并在折叠区说明降级原因（便于模型与用户对齐"哪里没画出来"）。
 *
 * 视觉：面板沿用应用既有"输出块"的样子（surface-container-lowest + 细边框 + shadow-sm +
 * chamfer-tr 切角），内层组件一律走 tokens.ts 的令牌。
 */

import { Fragment, lazy, Suspense, useCallback, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { useThemeStore } from "../../stores/themeStore";
import { A2UI_COMPONENTS } from "./catalog";
import { A2uiStageArt } from "./A2uiStageArt";
import { A2UI_FORM_FLAGS, borderFormClasses, decorFormClasses, typographyFormClasses } from "./formFlags";
import "./themes/fonts.css";
import "./themes/packs.generated.css";
import "./themes/recipes.css";
import "./themes/cleanroom.css";
import { styleProfileForTheme } from "./themes/recipes";
import { buildIdempotencyKey, isSnapshotStale, useSurfaceActionStore } from "./submit";
import { applyLocalOp, buildSurfaceTree, safeLabel } from "./surfaceModel";
import { SHAPE, ENTER, TEXT } from "./tokens";
import type { A2uiComponentDef, A2uiSurfaceSnapshot, A2uiTreeNode } from "./types";

function UnsupportedComponent({ def }: { def: A2uiComponentDef }): ReactNode {
  return (
    <div
      className={`${SHAPE.m} border border-dashed border-outline-variant px-3 py-2 ${TEXT.body.s} text-on-surface-variant`}
    >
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

function comparableTitle(value: string): string {
  return value.replace(/\d{4}年/g, "").replace(/[\s·•:：,，\-—_]/g, "");
}

/**
 * R1 试点开关：**构建期**读环境变量，默认关闭。
 *
 * 为什么用环境变量而不是 `A2UI_FORM_FLAGS` 里的常量：试点要 import 一整个
 * `@radix-ui/themes`（含 812KB 原始 CSS），必须让开关关闭时这段代码与它的 CSS
 * **连 chunk 都不生成**。`import.meta.env.X` 在 transform 阶段就被替换成字面量，
 * 于是 `false` 分支连同 `import()` 一起被 tree-shake；用普通 const 做不到这一点。
 *
 * 打开方式（只用于测量，不写进任何 .env）：
 *   VITE_A2UI_RADIX_THEMES=1 npm run build
 */
const RADIX_THEMES_PILOT = import.meta.env.VITE_A2UI_RADIX_THEMES === "1";
const LazyRadixThemeScope = RADIX_THEMES_PILOT
  ? lazy(() =>
      import("./radixThemesPilot").then((module) => ({ default: module.A2uiRadixThemeScope })),
    )
  : null;

export function A2uiSurfaceCard({ snapshot }: { snapshot: A2uiSurfaceSnapshot }): ReactNode {
  const a2uiThemeMode = useThemeStore((state) => state.a2uiThemeMode);
  const a2uiSubmit = useThemeStore((state) => state.a2uiSubmit);
  const submit = useSurfaceActionStore((state) => state.submit);
  const latestRevisions = useSurfaceActionStore((state) => state.latestRevisions);
  const submittedKeys = useSurfaceActionStore((state) => state.submittedKeys);
  // L1 本地交互（REQ-106）：dataModel 从"快照里的一段只读数据"变成"这张卡片自己的可变状态"。
  // local 动作只改这里——不组载荷、不发请求、不进上下文，因此不花 token、不起 run。
  // 刷新 / 换窗口回到快照值：本地状态属于这次渲染，不是持久化（持久化是另一条线的事）。
  const [dataModel, setDataModel] = useState<Record<string, unknown>>(snapshot.dataModel);
  // REQ-112：visible 要读 dataModel，所以建树依赖本地状态。卡片组件数上限 200，
  // 每次本地动作重建一棵树的代价远低于在渲染层到处插条件判断的复杂度。
  const tree = useMemo(
    () => buildSurfaceTree(snapshot.components, { dataModel }),
    [snapshot.components, dataModel],
  );
  // 快照换代（模型原地更新了同一 surface）时本地状态回到新快照：旧版本的本地改动不该串到新版本。
  // 渲染期重置是 React 认可的派生写法——只在 key 变化时执行一次，不会循环。
  const snapshotKey = `${snapshot.surfaceId}:${snapshot.revision}`;
  const initializedKey = useRef(snapshotKey);
  if (initializedKey.current !== snapshotKey) {
    initializedKey.current = snapshotKey;
    setDataModel(snapshot.dataModel);
  }
  const runLocalAction = useCallback(
    (action: { op: string; path: string; value?: unknown }) => {
      setDataModel((prev) => applyLocalOp(prev, action.op, action.path, action.value));
    },
    [],
  );
  // "已提交"是**按按钮**判定的（同一张卡上的另一个选项仍然可以改选）：
  // 命中幂等键说明这颗按钮的这次选择已经落进会话，再点也只是重复。
  const isSubmitted = useCallback(
    (componentId: string, actionName: string) =>
      submittedKeys.has(
        buildIdempotencyKey(snapshot.surfaceId, componentId, snapshot.revision, actionName),
      ),
    [submittedKeys, snapshot.surfaceId, snapshot.revision],
  );
  // L2：不能提交时给出**具体原因**（没接通道 / 开关关了 / 这张卡片已过期），
  // 而不是静默变灰——用户需要知道为什么点不动。
  const submitHint = !submit
    ? "当前环境没有接提交通道（预览模式）"
    : !a2uiSubmit
      ? "设置里已关闭「界面提交」"
      : isSnapshotStale(snapshot.surfaceId, snapshot.revision, latestRevisions)
        ? "界面已更新，请按最新界面重新确认"
        : "";
  const canSubmit = Boolean(submit) && a2uiSubmit && submitHint === "";
  const ctx = useMemo(
    () => ({
      dataModel,
      surfaceId: snapshot.surfaceId,
      revision: snapshot.revision,
      submit,
      canSubmit,
      submitHint,
      isSubmitted,
      localAction: runLocalAction,
    }),
    [
      dataModel,
      snapshot.surfaceId,
      snapshot.revision,
      submit,
      canSubmit,
      submitHint,
      isSubmitted,
      runLocalAction,
    ],
  );
  const title = safeLabel(snapshot.title, 60) || safeLabel(snapshot.summary, 36);
  const firstChild = tree.root?.children[0];
  const duplicateHeading = firstChild?.def.component === "Text"
    && firstChild.def.props.variant === "headline"
    && comparableTitle(safeLabel(firstChild.def.props.text, 160)) === comparableTitle(title)
    ? firstChild.def.id : null;

  const renderNode = (node: A2uiTreeNode): ReactNode => {
    const Renderer = A2UI_COMPONENTS[node.def.component];
    const childNodes = node.children.filter((child) => node !== tree.root || child.def.id !== duplicateHeading).map((child) => (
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

  const summary = safeLabel(snapshot.summary, 200);
  const themeId = a2uiThemeMode === "app" ? "app" : snapshot.themeId || "neutral";
  const styleProfile = styleProfileForTheme(themeId);
  // 结构性降级（缺引用/环/超深）与「组件不认识」汇总到一处，便于模型与用户对齐哪里没画出来
  const degradations: string[] = [
    ...tree.issues.map((issue) => `${issue.kind}：${safeLabel(issue.detail, 80)}`),
    ...collectUnsupportedLabels(tree.root),
  ];

  const card = (
    <section
      className={`a2ui-surface ${ENTER} flex w-full min-w-0 flex-col gap-2.5 ${SHAPE.l} chamfer-tr overflow-hidden border border-outline-variant bg-surface-container-lowest p-3.5 shadow-sm`}
      data-a2ui-surface={snapshot.surfaceId}
      data-a2ui-revision={snapshot.revision}
      data-a2ui-theme={themeId}
      data-a2ui-style={styleProfile}
      data-a2ui-borders={borderFormClasses(A2UI_FORM_FLAGS.borders).scope}
      data-a2ui-typography={typographyFormClasses(A2UI_FORM_FLAGS.typography).scope}
      aria-label="生成的界面"
    >
      <header className="a2ui-surface-header flex min-w-0 flex-col gap-0.5">
        <h2 className={`a2ui-surface-title m-0 ${TEXT.headline.l} text-on-surface`}>{title || "生成的界面"}</h2>
        {summary && summary !== title ? <p className="sr-only">{summary}</p> : null}
      </header>

      {tree.root ? (
        <div className="a2ui-surface-body flex w-full min-w-0 flex-col gap-2.5">{renderNode(tree.root)}</div>
      ) : (
        <div
          className={`${SHAPE.m} border border-dashed border-outline-variant px-3 py-2 ${TEXT.body.s} text-on-surface-variant`}
        >
          界面数据不完整，未能渲染（缺少根组件 root）。
        </div>
      )}

      {degradations.length > 0 ? (
        <details className={`${SHAPE.m} border border-outline-variant px-2.5 py-1.5`}>
          <summary className={`cursor-pointer ${TEXT.body.s} text-on-surface-variant`}>
            已降级渲染（{degradations.length} 项）
          </summary>
          <ul className={`mt-1 flex flex-col gap-0.5 ${TEXT.body.s} text-on-surface-variant/80`}>
            {degradations.slice(0, 8).map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </details>
      ) : null}
    </section>
  );

  // 装饰层：抽象图形背景 + 磨砂玻璃。舞台层带 data-a2ui-theme，让图形能取到该主题包的
  // 色角色（主题包变量声明在带该属性的元素上，所以必须复制一份到舞台）。
  const decorated = decorFormClasses(A2UI_FORM_FLAGS.decor).scope ? (
    <div
      className="a2ui-stage"
      data-a2ui-decor={decorFormClasses(A2UI_FORM_FLAGS.decor).scope}
      data-a2ui-theme={themeId}
      data-a2ui-art={styleProfile}
    >
      {styleProfile === "technical" || styleProfile === "neutral" ? null : <A2uiStageArt />}
      {card}
    </div>
  ) : (
    card
  );

  // R1 试点：只在开关打开时把 surface 包进 Themes 的范围；关闭时这里就是原样返回，
  // 连 lazy 引用都不存在（见文件上方的 RADIX_THEMES_PILOT 说明）。
  if (!LazyRadixThemeScope) return decorated;
  return (
    <Suspense fallback={decorated}>
      <LazyRadixThemeScope themeId={themeId}>{decorated}</LazyRadixThemeScope>
    </Suspense>
  );
}
