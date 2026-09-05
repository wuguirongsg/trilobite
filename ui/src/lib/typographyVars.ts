import type { CSSProperties } from "react";
import type { TypographyConfig } from "../stores/typographyStore";

// 自定义排版配置 → CSS 自定义属性变量。从 Editor.tsx 抽离，行为保持一致。

export type TypographyVariables = CSSProperties & Record<`--custom-${string}`, string>;

export function getTypographyVariables(config: TypographyConfig): TypographyVariables {
  const variables = {
    "--custom-body-font": config.body.fontFamily,
    "--custom-body-size": `${config.body.fontSize}px`,
    "--custom-body-color": config.body.color,
    "--custom-list-font": config.list.fontFamily,
    "--custom-list-size": `${config.list.fontSize}px`,
    "--custom-list-color": config.list.color,
    "--custom-table-font": config.table.fontFamily,
    "--custom-table-size": `${config.table.fontSize}px`,
    "--custom-table-color": config.table.color,
    "--custom-paragraph-spacing": `${config.paragraphSpacing}px`,
    "--custom-line-height": String(config.lineHeight),
    "--custom-code-font": config.code.fontFamily,
    "--custom-code-size": `${config.code.fontSize}px`,
    "--custom-quote-font": config.quote.fontFamily,
    "--custom-quote-size": `${config.quote.fontSize}px`,
  } as TypographyVariables;

  ([1, 2, 3, 4, 5, 6] as const).forEach((level) => {
    const heading = config.headings[level];
    variables[`--custom-h${level}-font`] = heading.fontFamily;
    variables[`--custom-h${level}-size`] = `${heading.fontSize}px`;
    variables[`--custom-h${level}-color`] = heading.color;
    variables[`--custom-h${level}-weight`] = heading.bold ? "700" : "400";
    variables[`--custom-h${level}-before`] = `${heading.spaceBefore}px`;
    variables[`--custom-h${level}-after`] = `${heading.spaceAfter}px`;
  });

  return variables;
}
