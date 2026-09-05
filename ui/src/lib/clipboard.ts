import { writeText, writeHtml } from "@tauri-apps/plugin-clipboard-manager";
import { marked, Renderer, type Tokens } from "marked";
import { getHtmlCopyTheme, type HtmlCopyTheme } from "./htmlCopyTheme";


function escapeHtml(value: string): string {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function escapeAttribute(value: string): string {
  return escapeHtml(value).replace(/'/g, "&#39;");
}

function textFallbackFromHtml(html: string): string {
  return html
    .replace(/<br\s*\/?>/gi, "\n")
    .replace(/<\/(p|div|h[1-6]|li|blockquote|tr|pre)>/gi, "\n")
    .replace(/<[^>]+>/g, "")
    .replace(/&nbsp;/g, " ")
    .replace(/&amp;/g, "&")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&quot;/g, "\"")
    .replace(/&#39;/g, "'")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

function buildWechatRenderer(theme: HtmlCopyTheme): Renderer {
  const renderer = new Renderer();
  let section = 0;
  const headingFont = theme.headingFont ? `font-family:${theme.headingFont};` : "";

  renderer.heading = ({ tokens, depth }: Tokens.Heading) => {
    const level = Math.min(Math.max(depth, 1), 6);
    const index = level === 2 ? `<span leaf="" style="color:${theme.accent};margin-right:8px;font-size:12px;letter-spacing:.08em;">${String(++section).padStart(2, "0")}</span>` : "";
    const styles: Record<number, string> = {
      1: `margin:32px 0 24px;color:${theme.ink};font-size:26px;line-height:1.35;font-weight:700;${headingFont}`,
      2: `margin:30px 0 16px;font-size:20px;line-height:1.45;font-weight:700;${headingFont}${theme.heading2}`,
      3: `margin:24px 0 12px;color:${theme.ink};font-size:17px;line-height:1.5;font-weight:700;${headingFont}`,
      4: `margin:20px 0 10px;color:${theme.ink};font-size:16px;line-height:1.5;font-weight:700;`,
      5: `margin:18px 0 8px;color:${theme.muted};font-size:15px;line-height:1.5;font-weight:700;`,
      6: `margin:16px 0 8px;color:${theme.muted};font-size:14px;line-height:1.5;font-weight:700;`,
    };
    return `<h${level} style="${styles[level]}">${index}${renderer.parser.parseInline(tokens)}</h${level}>\n`;
  };

  renderer.paragraph = ({ tokens }: Tokens.Paragraph) =>
    `<p style="margin:0 0 18px;color:${theme.ink};font-size:16px;line-height:1.85;letter-spacing:.02em;">${renderer.parser.parseInline(tokens)}</p>\n`;

  renderer.blockquote = ({ tokens }: Tokens.Blockquote) =>
    `<blockquote style="margin:20px 0;padding:12px 15px;border-left:4px solid ${theme.primary};color:${theme.muted};background:${theme.soft};">${renderer.parser.parse(tokens)}</blockquote>\n`;

  renderer.list = ({ ordered, start, items }: Tokens.List) => {
    const tag = ordered ? "ol" : "ul";
    const startAttr = ordered && start !== "" && start !== 1 ? ` start="${start}"` : "";
    const style = `margin:0 0 18px;padding-left:1.45em;color:${theme.ink};font-size:16px;line-height:1.8;`;
    return `<${tag}${startAttr} style="${style}">\n${items.map((item) => renderer.listitem(item)).join("")}</${tag}>\n`;
  };

  renderer.listitem = ({ task, checked, tokens }: Tokens.ListItem) => {
    const checkbox = task ? `<span style="margin-right:6px;">${checked ? "☑" : "☐"}</span>` : "";
    return `<li style="margin:4px 0;padding-left:2px;">${checkbox}${renderer.parser.parse(tokens)}</li>\n`;
  };

  renderer.code = ({ text, lang }: Tokens.Code) => {
    const langLabel = lang
      ? `<span leaf="" style="display:block;margin:0 0 8px;color:#a7f3d0;font-size:12px;line-height:1;">${escapeHtml(lang)}</span>`
      : "";
    return `<pre style="display:block;margin:20px 0;padding:15px 16px;background:#1f2937;color:#e5e7eb;border-radius:7px;overflow-x:auto;font-family:Menlo,Monaco,Consolas,'Courier New',monospace;font-size:13px;line-height:1.7;white-space:pre;">${langLabel}<code>${escapeHtml(text)}</code></pre>\n`;
  };

  renderer.codespan = ({ text }: Tokens.Codespan) =>
    `<code style="font-family:Menlo,Monaco,Consolas,'Courier New',monospace;font-size:85%;background:${theme.soft};color:${theme.primary};border-radius:3px;padding:2px 5px;">${escapeHtml(text)}</code>`;

  renderer.strong = ({ tokens }: Tokens.Strong) =>
    `<strong style="font-weight:700;color:${theme.primary};">${renderer.parser.parseInline(tokens)}</strong>`;

  renderer.em = ({ tokens }: Tokens.Em) =>
    `<em style="font-style:italic;color:${theme.muted};">${renderer.parser.parseInline(tokens)}</em>`;

  renderer.del = ({ tokens }: Tokens.Del) =>
    `<del style="color:${theme.muted};">${renderer.parser.parseInline(tokens)}</del>`;

  renderer.link = ({ href, title, tokens }: Tokens.Link) => {
    const titleAttr = title ? ` title="${escapeAttribute(title)}"` : "";
    return `<a href="${escapeAttribute(href)}"${titleAttr} style="color:${theme.primary};text-decoration:none;border-bottom:1px solid ${theme.border};">${renderer.parser.parseInline(tokens)}</a>`;
  };

  renderer.image = ({ href, title, text }: Tokens.Image) => {
    const titleAttr = title ? ` title="${escapeAttribute(title)}"` : "";
    const altAttr = text ? ` alt="${escapeAttribute(text)}"` : "";
    return `<img src="${escapeAttribute(href)}"${altAttr}${titleAttr} style="max-width:100%;height:auto;display:block;margin:20px auto;border-radius:6px;" />`;
  };

  renderer.hr = () =>
    `<hr style="border:0;border-top:1px solid ${theme.border};margin:30px 0;" />\n`;

  renderer.table = ({ header, rows }: Tokens.Table) => {
    const head = `<thead><tr>${header.map((cell) => renderer.tablecell({ ...cell, header: true })).join("")}</tr></thead>`;
    const body = `<tbody>${rows
      .map((row) => `<tr>${row.map((cell) => renderer.tablecell(cell)).join("")}</tr>`)
      .join("")}</tbody>`;
    return `<table style="width:100%;border-collapse:collapse;margin:20px 0;font-size:14px;line-height:1.65;">${head}${body}</table>\n`;
  };

  renderer.tablecell = ({ tokens, header, align }: Tokens.TableCell) => {
    const tag = header ? "th" : "td";
    const alignStyle = align ? `text-align:${align};` : "text-align:left;";
    const cellStyle = `border:1px solid ${theme.border};padding:8px 10px;color:${theme.ink};`;
    return `<${tag} style="${header ? `${cellStyle}background:${theme.soft};font-weight:700;` : cellStyle}${alignStyle}">${renderer.parser.parseInline(tokens)}</${tag}>`;
  };

  renderer.br = () => "<br />";

  return renderer;
}

/** Exported for regression tests and for future HTML-file export parity. */
export function renderMarkdownForHtmlCopy(markdown: string): string {
  const html = marked.parse(markdown, {
    async: false,
    breaks: true,
    gfm: true,
    renderer: buildWechatRenderer(getHtmlCopyTheme()),
  }) as string;
  return wrapTextLeaves(html);
}

function wrapTextLeaves(html: string): string {
  if (typeof DOMParser === "undefined") return html;
  const doc = new DOMParser().parseFromString(html, "text/html");
  const walker = doc.createTreeWalker(doc.body, NodeFilter.SHOW_TEXT);
  const nodes: Text[] = [];
  while (walker.nextNode()) nodes.push(walker.currentNode as Text);
  for (const node of nodes) {
    if (!node.nodeValue?.trim() || node.parentElement?.closest("code")) continue;
    const leaf = doc.createElement("span");
    leaf.setAttribute("leaf", "");
    leaf.textContent = node.nodeValue;
    node.parentNode?.replaceChild(leaf, node);
  }
  return doc.body.innerHTML;
}

async function writeMarkdownAsHtml(markdown: string): Promise<void> {
  // arboard wraps HTML on macOS, so pass a fragment as the rich HTML payload.
  const html = renderMarkdownForHtmlCopy(markdown);
  await writeHtml(html, textFallbackFromHtml(html));
}

// ── 右键菜单入口：接收 note.body（纯 Markdown 正文） ─────────

export async function copyNoteAsMarkdown(markdown: string): Promise<void> {
  await writeText(markdown);
}

export async function copyNoteAsHtml(markdown: string): Promise<void> {
  await writeMarkdownAsHtml(markdown);
}

// ── Editor 内联复制按钮：editor 实例已挂载，用 blocksToMarkdownLossy 取内容 ──

export async function copyEditorAsMarkdown(editor: any): Promise<void> {
  const md: string = await editor.blocksToMarkdownLossy(editor.document);
  await writeText(md);
}

export async function copyEditorAsHtml(editor: any): Promise<void> {
  // 用 blocksToMarkdownLossy 取准确内容，再 marked 渲染为 HTML
  const md: string = await editor.blocksToMarkdownLossy(editor.document);
  await writeMarkdownAsHtml(md);
}
