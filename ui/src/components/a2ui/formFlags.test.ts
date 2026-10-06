import { describe, expect, it } from "vitest";
import { A2UI_FORM_FLAGS, dataTableFormClasses, progressFormClasses, statFormClasses } from "./formFlags";

describe("R3 形制切片开关", () => {
  it("DataTable 切片默认开启", () => {
    expect(A2UI_FORM_FLAGS.dataTable).toBe(true);
  });

  it("开启时给出形制对齐后的类名", () => {
    const on = dataTableFormClasses(true);
    expect(on.table).toContain("min-w-[32rem]"); // 窄屏不压扁列宽
    expect(on.headRule).toBe("border-outline"); // 表头线比行线更实
    expect(on.rowRule).toBe("border-outline-variant");
    expect(on.rowHover).toBe("hover:bg-surface-container"); // 交互态用实色令牌
    expect(on.numeric).toBe("tabular-nums"); // 数值列等宽数字（Tailwind 工具类，依赖 base 层 --tw-* 默认值）
    expect(on.cellPadding).toBe("py-2");
    // 令牌纪律：不给 var() 颜色叠透明度（改造前的 /50 正是这类写法）
    expect(on.rowRule).not.toContain("/");
    expect(on.headRule).not.toContain("/");
  });

  it("关闭时逐项回到改造前的自有样式（回退路径可达，且不是空实现）", () => {
    const off = dataTableFormClasses(false);
    expect(off.table).toBe("a2ui-table w-full border-collapse");
    expect(off.headRule).toBe("border-outline-variant");
    expect(off.rowRule).toBe("border-outline-variant/50");
    expect(off.rowHover).toBe("");
    expect(off.cellPadding).toBe("py-1.5");
    expect(off.numeric).toBe("");
    expect(off.headerNowrap).toBe("");
  });

  it("开关只承载外观类名，不携带任何语义 / 提交字段", () => {
    expect(Object.keys(dataTableFormClasses(true)).sort()).toEqual([
      "cellPadding",
      "headRule",
      "headerNowrap",
      "numeric",
      "rowHover",
      "rowRule",
      "table",
    ]);
  });

  it("R3-2 的两片开关默认开启", () => {
    expect(A2UI_FORM_FLAGS.stat).toBe(true);
    expect(A2UI_FORM_FLAGS.progress).toBe(true);
  });

  it("R3-2 Stat：开启时数值等宽、hint 带标记（字重由 recipes.css 落）", () => {
    expect(statFormClasses(true)).toEqual({ value: "tabular-nums", hint: "" });
  });

  it("R3-2 Stat：关闭时回到改造前（数值无等宽、hint 连标记都不输出）", () => {
    expect(statFormClasses(false)).toEqual({ value: "", hint: undefined });
  });

  it("R3-2 Progress：开启时用 M3 的 track 角色，关闭时回到 surface-container", () => {
    expect(progressFormClasses(true)).toEqual({
      track: "bg-surface-container-highest",
      ring: "stroke-surface-container-highest",
    });
    expect(progressFormClasses(false)).toEqual({
      track: "bg-surface-container",
      ring: "stroke-surface-container",
    });
  });
});
