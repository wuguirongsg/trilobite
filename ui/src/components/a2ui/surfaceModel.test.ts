import { describe, expect, it } from "vitest";
import { parseUiSurfacePayload } from "./parseSurface";
import {
  buildSurfaceTree,
  childIdsFromProps,
  MAX_DEPTH,
  resolveBinding,
  resolvePointer,
  safeLabel,
} from "./surfaceModel";
import type { A2uiComponentDef } from "./types";

const def = (
  id: string,
  component: string,
  props: Record<string, unknown> = {},
): A2uiComponentDef => ({ id, component, props });

describe("parseUiSurfacePayload", () => {
  it("parses the sidecar render_ui payload into a snapshot", () => {
    const snapshot = parseUiSurfacePayload(
      JSON.stringify({
        ok: true,
        ui_surface: {
          surface_id: "deploy_plan",
          revision: 2,
          catalog_id: "https://trilobite.app/catalogs/m3/v1",
          theme_id: "serious",
          summary: "三个部署方案对比",
          title: "部署方案",
          components: [
            { id: "root", component: "Column", props: { children: ["c1"] } },
            { id: "c1", component: "Text", props: { text: "hello" } },
          ],
          data_model: { budget: 1200 },
        },
      }),
    );
    expect(snapshot).not.toBeNull();
    expect(snapshot?.surfaceId).toBe("deploy_plan");
    expect(snapshot?.revision).toBe(2);
    expect(snapshot?.themeId).toBe("serious");
    expect(snapshot?.summary).toBe("三个部署方案对比");
    expect(snapshot?.title).toBe("部署方案");
    expect(snapshot?.components.map((item) => item.id)).toEqual(["root", "c1"]);
    expect(snapshot?.dataModel).toEqual({ budget: 1200 });
  });

  it("returns null instead of throwing for bad or rejected payloads", () => {
    expect(parseUiSurfacePayload(undefined)).toBeNull();
    expect(parseUiSurfacePayload("not json")).toBeNull();
    expect(parseUiSurfacePayload(JSON.stringify({ ok: false, errors: [] }))).toBeNull();
    expect(parseUiSurfacePayload(JSON.stringify({ ok: true }))).toBeNull();
    expect(parseUiSurfacePayload(JSON.stringify({ ok: true, ui_surface: { revision: 1 } }))).toBeNull();
  });

  it("drops malformed components and tolerates a missing data model", () => {
    const snapshot = parseUiSurfacePayload(
      JSON.stringify({
        ok: true,
        ui_surface: {
          surface_id: "s1",
          revision: 1,
          summary: "s",
          components: [{ id: "root", component: "Column" }, { component: "Text" }, "junk", null],
        },
      }),
    );
    expect(snapshot?.components).toHaveLength(1);
    expect(snapshot?.components[0]?.props).toEqual({});
    expect(snapshot?.dataModel).toEqual({});
    expect(snapshot?.title).toBeUndefined();
  });
});

describe("childIdsFromProps", () => {
  it("accepts plain ids, { id } objects and templates", () => {
    expect(
      childIdsFromProps({
        children: ["a", { id: "b" }, { template: { componentId: "c", path: "/items" } }],
      }),
    ).toEqual(["a", "b", "c"]);
  });

  it("ignores junk entries and non-array values", () => {
    expect(childIdsFromProps({ children: "a" })).toEqual([]);
    expect(childIdsFromProps({ children: [{}, null, 3, { id: "" }] })).toEqual([]);
  });
});

describe("buildSurfaceTree", () => {
  it("builds a tree from the flat adjacency list", () => {
    const tree = buildSurfaceTree([
      def("card", "Card", { children: ["title"] }),
      def("root", "Column", { children: ["card"] }),
      def("title", "Text", { text: "hi" }),
    ]);
    expect(tree.issues).toEqual([]);
    expect(tree.root?.def.id).toBe("root");
    expect(tree.root?.children[0]?.def.id).toBe("card");
    expect(tree.root?.children[0]?.children[0]?.def.id).toBe("title");
  });

  it("reports a missing root when components exist", () => {
    const tree = buildSurfaceTree([def("a", "Text", { text: "x" })]);
    expect(tree.root).toBeNull();
    expect(tree.issues.map((issue) => issue.kind)).toEqual(["missing-root"]);
  });

  it("stays silent for a genuinely empty surface", () => {
    const tree = buildSurfaceTree([]);
    expect(tree.root).toBeNull();
    expect(tree.issues).toEqual([]);
  });

  it("skips dangling references but keeps rendering", () => {
    const tree = buildSurfaceTree([
      def("root", "Column", { children: ["ghost", "kept"] }),
      def("kept", "Text", { text: "kept" }),
    ]);
    expect(tree.root?.children.map((child) => child.def.id)).toEqual(["kept"]);
    expect(tree.issues[0]).toMatchObject({ kind: "unknown-ref" });
  });

  it("cuts cycles instead of looping forever", () => {
    const tree = buildSurfaceTree([
      def("root", "Column", { children: ["a"] }),
      def("a", "Column", { children: ["root"] }),
    ]);
    expect(tree.issues.map((issue) => issue.kind)).toContain("cycle");
    expect(tree.root?.children[0]?.children).toEqual([]);
  });

  it("truncates beyond the max depth", () => {
    const components: A2uiComponentDef[] = [def("root", "Column", { children: ["n1"] })];
    for (let i = 1; i <= MAX_DEPTH; i += 1) {
      components.push(def(`n${i}`, "Column", { children: [`n${i + 1}`] }));
    }
    const tree = buildSurfaceTree(components);
    expect(tree.issues.some((issue) => issue.kind === "depth-exceeded")).toBe(true);
  });
});

describe("visible 条件渲染（REQ-112）", () => {
  it("缺省视为显示", () => {
    const tree = buildSurfaceTree([
      def("root", "Column", { children: ["t"] }),
      def("t", "Text", { text: "hi" }),
    ]);
    expect(tree.root?.children.map((child) => child.def.id)).toEqual(["t"]);
  });

  it("字面量 false 时整棵子树都不建", () => {
    const tree = buildSurfaceTree([
      def("root", "Column", { children: ["hidden"] }),
      def("hidden", "Column", { children: ["t"], visible: false }),
      def("t", "Text", { text: "hi" }),
    ]);
    expect(tree.root?.children).toEqual([]);
    // 被隐藏的子树不该被误报成悬空引用
    expect(tree.issues).toEqual([]);
  });

  it("绑定到 dataModel 的布尔值", () => {
    const components = [
      def("root", "Column", { children: ["t"] }),
      def("t", "Text", { text: "详情", visible: { path: "/open" } }),
    ];
    expect(buildSurfaceTree(components, { dataModel: { open: false } }).root?.children).toEqual([]);
    expect(buildSurfaceTree(components, { dataModel: { open: true } }).root?.children).toHaveLength(1);
    // 路径不存在按未满足处理：宁可少显示，也不要"数据没到就整块露出来"
    expect(buildSurfaceTree(components, { dataModel: {} }).root?.children).toEqual([]);
  });
});

describe("resolvePointer / resolveBinding", () => {
  const model = { budget: 1200, plan: { name: "B", tags: ["fast", "cheap"] }, flag: true };

  it("resolves nested pointers, arrays and missing keys", () => {
    expect(resolvePointer(model, "/budget")).toBe(1200);
    expect(resolvePointer(model, "/plan/name")).toBe("B");
    expect(resolvePointer(model, "/plan/tags/1")).toBe("cheap");
    expect(resolvePointer(model, "/plan/tags/9")).toBeUndefined();
    expect(resolvePointer(model, "/nope/deep")).toBeUndefined();
    expect(resolvePointer(model, "/")).toEqual(model);
  });

  it("resolves literal and bound prop values", () => {
    expect(resolveBinding("字面量", model)).toBe("字面量");
    expect(resolveBinding(42, model)).toBe("42");
    expect(resolveBinding(true, model)).toBe("true");
    expect(resolveBinding({ path: "/budget" }, model)).toBe("1200");
    expect(resolveBinding({ path: "/plan" }, model)).toBe('{"name":"B","tags":["fast","cheap"]}');
    expect(resolveBinding({ path: "/missing" }, model)).toBe("");
    expect(resolveBinding({ other: "x" }, model)).toBe("");
    expect(resolveBinding(null, model)).toBe("");
  });
});

describe("safeLabel", () => {
  it("strips angle brackets and truncates", () => {
    expect(safeLabel("<b>加粗</b>")).toBe("b加粗/b");
    expect(safeLabel("x".repeat(80), 10)).toBe(`${"x".repeat(10)}…`);
    expect(safeLabel(123)).toBe("");
  });
});
