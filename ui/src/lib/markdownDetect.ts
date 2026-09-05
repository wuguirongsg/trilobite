// 粘贴内容的格式检测：判断纯文本是否像 Markdown、HTML 是否含语义标签/表格。
// 从 Editor.tsx 抽离，行为保持一致。

export const looksLikeMarkdown = (text: string) => {
  const trimmed = text.trim();
  if (!trimmed) return false;
  const patterns = [
    /^#{1,6}\s+\S/m,
    /(?:^|\n)\s{0,3}(?:[-*+]\s+\S|\d+\.\s+\S|>\s+\S)/,
    /(?:^|\n)\s{0,3}(```|~~~)/,
    /\*\*(?!\s).{1,240}?\*\*/,
    /(?:^|[^\*])\*(?!\s).{1,120}?\*(?!\*)/,
    /`[^`\n]{1,120}`/,
    /\[[^\]\n]{1,120}\]\([^) \n]{1,500}\)/,
    /^\s*\|(.+\|)+\s*$/m,
  ];
  return patterns.some((pattern) => pattern.test(trimmed));
};

export const hasSemanticHtml = (html: string) => {
  if (!html.trim()) return false;
  try {
    const doc = new DOMParser().parseFromString(html, "text/html");
    return Boolean(
      doc.body.querySelector(
        [
          "h1",
          "h2",
          "h3",
          "h4",
          "h5",
          "h6",
          "strong",
          "b",
          "em",
          "i",
          "u",
          "s",
          "del",
          "strike",
          "a",
          "ul",
          "ol",
          "li",
          "blockquote",
          "pre",
          "code",
          "table",
          "thead",
          "tbody",
          "tr",
          "th",
          "td",
          "img",
          "figure",
        ].join(","),
      ),
    );
  } catch {
    return /<\/?(h[1-6]|strong|b|em|i|u|s|del|strike|a|ul|ol|li|blockquote|pre|code|table|img|figure)\b/i.test(html);
  }
};

export const hasHtmlTable = (html: string) => {
  if (!html.trim()) return false;
  try {
    const doc = new DOMParser().parseFromString(html, "text/html");
    return Boolean(doc.body.querySelector("table"));
  } catch {
    return /<table\b/i.test(html);
  }
};
