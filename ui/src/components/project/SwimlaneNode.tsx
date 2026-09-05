import { register } from "@antv/x6-react-shape";

/**
 * 泳道边框走 X6 SVG primer（body stroke），背景用米色（React + SVG 同步，避免旧节点 attrs 不更新）。
 */
const LANE_BEIGE = "#EFE6D6";

const laneBodyAttrs = {
  body: {
    fill: LANE_BEIGE,
    stroke: "var(--ink-outline)",
    strokeWidth: 2.5,
    rx: 12,
    ry: 12,
  },
};

export function SwimlaneNodeComponent({ node }: { node: any }) {
  const data = node.getData() || {};
  const title = data.title || "纵向泳道";

  return (
    <div className="w-full h-full flex flex-col rounded-xl overflow-hidden" style={{ backgroundColor: LANE_BEIGE }}>
      {/* 顶部表头 */}
      <div className="h-10 w-full bg-primary flex items-center justify-center px-4 select-none shrink-0">
        <span className="text-sm font-semibold text-on-primary truncate">
          {title}
        </span>
      </div>
      <div className="flex-1 w-full bg-transparent" />
    </div>
  );
}

export function SwimlaneHorizontalNodeComponent({ node }: { node: any }) {
  const data = node.getData() || {};
  const title = data.title || "横向泳道";

  return (
    <div className="w-full h-full flex rounded-xl overflow-hidden" style={{ backgroundColor: LANE_BEIGE }}>
      {/* 左侧表头 */}
      <div className="w-10 h-full bg-primary flex items-center justify-center py-4 select-none shrink-0">
        <span className="text-sm font-semibold text-on-primary [writing-mode:vertical-lr] rotate-180 truncate">
          {title}
        </span>
      </div>
      <div className="flex-1 h-full bg-transparent" />
    </div>
  );
}

register({
  shape: "swimlane-node",
  width: 220,
  height: 600,
  primer: "rect",
  attrs: laneBodyAttrs,
  component: SwimlaneNodeComponent,
});

register({
  shape: "swimlane-horizontal-node",
  width: 800,
  height: 160,
  primer: "rect",
  attrs: laneBodyAttrs,
  component: SwimlaneHorizontalNodeComponent,
});
