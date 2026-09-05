import { describe, expect, it } from "vitest";
import { hydrateInlineMathInBlocks } from "./hydrateInlineMath";

describe("hydrateInlineMathInBlocks", () => {
  it("converts $formula$ in paragraph text to mathInline nodes", () => {
    const blocks = [
      {
        type: "paragraph",
        content: [{ type: "text", text: "将 $h$ 个注意力头拼接", styles: {} }],
        children: [],
      },
    ];

    const result = hydrateInlineMathInBlocks(blocks);

    expect(result[0].content).toEqual([
      { type: "text", text: "将 ", styles: {} },
      { type: "mathInline", props: { formula: "h" } },
      { type: "text", text: " 个注意力头拼接", styles: {} },
    ]);
  });

  it("converts multiple inline formulas in one text node", () => {
    const blocks = [
      {
        type: "paragraph",
        content: [{ type: "text", text: "$a$ 和 $b$", styles: {} }],
        children: [],
      },
    ];

    const result = hydrateInlineMathInBlocks(blocks);

    expect(result[0].content).toEqual([
      { type: "mathInline", props: { formula: "a" } },
      { type: "text", text: " 和 ", styles: {} },
      { type: "mathInline", props: { formula: "b" } },
    ]);
  });

  it("does not convert $$ block math delimiters inside text", () => {
    const blocks = [
      {
        type: "paragraph",
        content: [{ type: "text", text: "块级 $$x$$ 不应拆分", styles: {} }],
        children: [],
      },
    ];

    const result = hydrateInlineMathInBlocks(blocks);

    expect(result[0].content).toEqual([
      { type: "text", text: "块级 $$x$$ 不应拆分", styles: {} },
    ]);
  });

  it("preserves existing mathInline nodes", () => {
    const blocks = [
      {
        type: "paragraph",
        content: [{ type: "mathInline", props: { formula: "h" } }],
        children: [],
      },
    ];

    expect(hydrateInlineMathInBlocks(blocks)).toEqual(blocks);
  });

  it("hydrates nested list children", () => {
    const blocks = [
      {
        type: "bulletListItem",
        content: [{ type: "text", text: "项 $M$", styles: {} }],
        children: [],
      },
    ];

    const result = hydrateInlineMathInBlocks(blocks);

    expect(result[0].content).toEqual([
      { type: "text", text: "项 ", styles: {} },
      { type: "mathInline", props: { formula: "M" } },
    ]);
  });

  it("hydrates inline math inside table cells", () => {
    const blocks = [
      {
        type: "table",
        content: {
          type: "tableContent",
          rows: [
            {
              cells: [
                [{ type: "text", text: "$z = x^2 - y^2$", styles: {} }],
                [{ type: "text", text: "马鞍面", styles: {} }],
              ],
            },
          ],
        },
        children: [],
      },
    ];

    const result = hydrateInlineMathInBlocks(blocks);

    expect(result[0].content.rows[0].cells[0]).toEqual([
      { type: "mathInline", props: { formula: "z = x^2 - y^2" } },
    ]);
    expect(result[0].content.rows[0].cells[1]).toEqual([
      { type: "text", text: "马鞍面", styles: {} },
    ]);
  });
});

