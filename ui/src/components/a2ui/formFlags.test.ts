import { describe, expect, it } from "vitest";
import {
  A2UI_FORM_FLAGS,
  borderFormClasses,
  buttonFormClasses,
  choiceLayoutFormClasses,
  decorFormClasses,
  dataTableFormClasses,
  emphasizeFormClasses,
  progressFormClasses,
  statFormClasses,
  tabsFormClasses,
  textFieldFormClasses,
  typographyFormClasses,
} from "./formFlags";
import { TEXT } from "./tokens";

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

  it("R3-3 / R3-4 的开关默认开启", () => {
    expect(A2UI_FORM_FLAGS.button).toBe(true);
    expect(A2UI_FORM_FLAGS.textField).toBe(true);
    expect(A2UI_FORM_FLAGS.borders).toBe(true);
    expect(A2UI_FORM_FLAGS.interactive).toBe(true);
  });

  it("R3-3 Button：开启时不再用不生成的 `/NN` hover 类，并带形态标记与待提交提示", () => {
    const on = buttonFormClasses(true);
    expect(on.form).toBe("r3");
    expect(on.pendingCue).toBe(true);
    // `bg-primary/90` 这类 var() 颜色 + 透明度的写法在产物里不存在，等于没有 hover 反馈
    expect(on.variant.primary).not.toContain("/");
    expect(on.variant.tonal).not.toContain("/");
    // order/borderless 本来就走实色令牌，回退与开启应一致
    expect(on.variant.outline).toContain("hover:bg-surface-container");
  });

  it("R3-3 Button：关闭时逐字回到改造前的类名与结构（回退可达，不是空实现）", () => {
    const off = buttonFormClasses(false);
    expect(off.form).toBeUndefined();
    expect(off.pendingCue).toBe(false);
    expect(off.variant.primary).toBe(
      "bg-primary text-on-primary border border-transparent hover:bg-primary/90",
    );
    expect(off.variant.tonal).toContain("hover:bg-primary-container/80");
  });

  it("R3-3 TextField：开启时焦点环交给 recipes.css、required 落进 DOM", () => {
    const on = textFieldFormClasses(true);
    expect(on.form).toBe("r3");
    expect(on.focus).toBe("focus:border-primary");
    expect(on.focus).not.toContain("ring-primary/30");
    expect(on.requiredAttr).toBe(true);
  });

  it("R3-3 TextField：关闭时回到改造前的两个类，required 不落 DOM", () => {
    const off = textFieldFormClasses(false);
    expect(off.form).toBeUndefined();
    expect(off.focus).toContain("focus:ring-primary/30");
    expect(off.requiredAttr).toBe(false);
  });

  it("R3-3 borders：开启时给 surface 输出范围标记，关闭时不输出", () => {
    expect(borderFormClasses(true)).toEqual({ scope: "on" });
    expect(borderFormClasses(false)).toEqual({ scope: undefined });
  });

  it("R3-4 ChoiceGroup：开启时给选项组输出填充标记，关闭时保留旧网格", () => {
    expect(choiceLayoutFormClasses(true)).toEqual({ fill: "on" });
    expect(choiceLayoutFormClasses(false)).toEqual({ fill: undefined });
  });

  it("装饰层切片：开启时输出舞台标记，关闭时不包裹也不画图", () => {
    expect(A2UI_FORM_FLAGS.decor).toBe(true);
    expect(decorFormClasses(true)).toEqual({ scope: "on" });
    expect(decorFormClasses(false)).toEqual({ scope: undefined });
  });

  it("排版切片：开启时给 surface 输出度量标记，关闭时不输出", () => {
    expect(A2UI_FORM_FLAGS.typography).toBe(true);
    expect(typographyFormClasses(true)).toEqual({ scope: "on" });
    expect(typographyFormClasses(false)).toEqual({ scope: undefined });
  });

  it("R3-4 Tabs：开启时去掉不生成的 hover 类并带形态标记，关闭时逐字回到旧类名", () => {
    const on = tabsFormClasses(true);
    expect(on.form).toBe("r3");
    expect(on.tab).not.toContain("hover:bg-on-surface/5");
    expect(on.tab).toContain("data-[state=active]:border-primary");

    const off = tabsFormClasses(false);
    expect(off.form).toBeUndefined();
    expect(off.tab).toContain("hover:bg-on-surface/5");
    // 回退态必须与改造前逐字一致（含 TEXT.label.l 的排版类）
    expect(off.tab).toContain("text-sm font-medium tracking-wide");
  });
});


describe("界面级强调排版切片", () => {
  it("默认开启", () => {
    expect(A2UI_FORM_FLAGS.emphasize).toBe(true);
  });

  it("开启时标题与数字都走强调档（更重更紧）", () => {
    const on = emphasizeFormClasses(true);
    expect(on.sectionTitle).toContain("tracking-tight");
    expect(on.statValue).toContain("tracking-tight");
    expect(on.statValue).not.toBe(on.sectionTitle); // 两个锚点不同档，层次还在
  });

  it("关闭时逐字回到改造前的字阶（回退可达，不是空实现）", () => {
    const off = emphasizeFormClasses(false);
    expect(off.sectionTitle).toBe(TEXT.title.l);
    expect(off.statValue).toBe(TEXT.headline.s);
  });

  it("只承载外观类名，不携带任何语义 / 提交字段", () => {
    expect(Object.keys(emphasizeFormClasses(true)).sort()).toEqual(["sectionTitle", "statValue"]);
  });
});
