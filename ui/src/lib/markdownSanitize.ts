import { defaultSchema } from "rehype-sanitize";

/**
 * 允许 Markdown 里的原始 HTML（工作区预览与结果文档共用）。
 *
 * README 普遍用 `<p align="center">` 居中 banner、用 badge 图片链接、用 `<details>`
 * 折叠长内容；`skipHtml` 会把它们整块丢掉，而 hast-util-sanitize 的默认 schema 又
 * 不认 `align`、不含 details/summary。这里在默认白名单上补齐这些标签与属性，
 * script / style / on* 事件仍会被剥掉——渲染的是不可信文本，不是可执行页面。
 */
export const markdownSanitizeSchema = {
  ...defaultSchema,
  tagNames: [
    ...(defaultSchema.tagNames ?? []),
    "details",
    "summary",
    "kbd",
    "sub",
    "sup",
    "center",
  ],
  attributes: {
    ...defaultSchema.attributes,
    // className 不在 hast-util-sanitize 的默认白名单里（默认的 `*` 只有 63 个属性），
    // 但项目靠它识别数学公式（tlb-math）、代码围栏语言（language-*）与 mermaid/d2 图表。
    // class 本身不可执行，脚本与事件处理器仍会被剥掉。
    "*": [...(defaultSchema.attributes?.["*"] ?? []), "className", "dir"],
    // code 有比 `*` 更具体的默认规则（只放行 language-* 与 math-inline/math-display），
    // 项目的数学标记是 tlb-math / tlb-math-display，必须显式补进 code 的白名单。
    code: [
      [
        "className",
        /^language-/,
        "tlb-math",
        "tlb-math-display",
        "math-inline",
        "math-display",
      ],
    ],
    img: [...(defaultSchema.attributes?.img ?? []), "align", "width", "height"],
    a: [...(defaultSchema.attributes?.a ?? []), "target", "rel"],
  },
} as typeof defaultSchema;
