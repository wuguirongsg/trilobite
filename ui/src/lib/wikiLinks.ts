/** Obsidian-compatible wiki links. Keep the source text untouched in Markdown. */
export interface WikiLink {
  raw: string;
  target: string;
  displayText: string;
}

export interface CompletedWikiLinkInput {
  index: number;
  target: string;
  displayText: string;
}

const WIKI_LINK = /\[\[([^\]|]+)(?:\|([^\]]+))?\]\]/g;
const INKNOTE_WIKI_LINK =
  /\[([^\]]*)\]\((?:https:\/\/inknote\.local\/|inknote:\/\/note\/)([^)\s]+)(?:\s+"[^"]*")?\)/g;
const LEGACY_WIKI_LINK_PREFIX = "inknote://note/";
const WIKI_LINK_PREFIX = "https://inknote.local/";

function decodeWikiLinkTarget(encodedTarget: string): string {
  try {
    return decodeURIComponent(encodedTarget);
  } catch {
    return encodedTarget;
  }
}

export function parseWikiLinks(markdown: string): WikiLink[] {
  const links: WikiLink[] = [];
  for (const match of markdown.matchAll(WIKI_LINK)) {
    const target = match[1].split("#", 1)[0].trim();
    if (!target) continue;
    links.push({ raw: match[0], target, displayText: (match[2] ?? target).trim() || target });
  }
  return links;
}

export function createWikiLink(target: string, displayText?: string): string {
  const normalizedTarget = target.trim();
  const normalizedDisplay = displayText?.trim();
  return normalizedDisplay && normalizedDisplay !== normalizedTarget
    ? `[[${normalizedTarget}|${normalizedDisplay}]]`
    : `[[${normalizedTarget}]]`;
}

/** Matches the text state immediately before the second closing `]` is inserted. */
export function parseCompletedWikiLinkInput(textBefore: string): CompletedWikiLinkInput | null {
  const match = /\[\[([^\]|\n]+)(?:\|([^\]\n]+))?\]$/.exec(textBefore);
  if (!match) return null;
  const target = match[1].trim();
  const displayText = match[2]?.trim() || target.split("#", 1)[0].trim();
  if (!target || !displayText) return null;
  return { index: match.index, target, displayText };
}

/** Internal href used by BlockNote so wiki links behave like regular clickable links. */
export function wikiLinkHref(target: string): string {
  return `${WIKI_LINK_PREFIX}${encodeURIComponent(target.trim())}`;
}

/** Converts wiki links in a Markdown prose segment into links BlockNote can render. */
export function wikiLinksToMarkdownLinks(markdown: string): string {
  const replaceLinks = (text: string) => text.replace(WIKI_LINK, (raw, rawTarget: string, rawDisplay?: string) => {
    const target = rawTarget.trim();
    if (!target) return raw;
    const display = rawDisplay?.trim() || target.split("#", 1)[0].trim() || target;
    return `[${display}](${wikiLinkHref(target)})`;
  });
  const replaceOutsideInlineCode = (line: string) => {
    let result = "";
    let cursor = 0;
    let delimiter = "";
    for (const match of line.matchAll(/`+/g)) {
      const start = match.index ?? 0;
      const segment = line.slice(cursor, start);
      result += delimiter ? segment : replaceLinks(segment);
      const ticks = match[0];
      result += ticks;
      if (!delimiter) delimiter = ticks;
      else if (delimiter === ticks) delimiter = "";
      cursor = start + ticks.length;
    }
    const tail = line.slice(cursor);
    return result + (delimiter ? tail : replaceLinks(tail));
  };

  let fence = "";
  return markdown.split("\n").map((line) => {
    const trimmed = line.trimStart();
    const marker = trimmed.startsWith("```") ? "```" : trimmed.startsWith("~~~") ? "~~~" : "";
    if (marker) {
      if (!fence) fence = marker;
      else if (fence === marker) fence = "";
      return line;
    }
    return fence ? line : replaceOutsideInlineCode(line);
  }).join("\n");
}

/** Restores BlockNote's internal link representation to portable Obsidian syntax. */
export function markdownLinksToWikiLinks(markdown: string): string {
  return markdown.replace(INKNOTE_WIKI_LINK, (_raw, rawDisplay: string, encodedTarget: string) => {
    return createWikiLink(decodeWikiLinkTarget(encodedTarget), rawDisplay);
  });
}

/**
 * Upgrades legacy BlockNote caches where wiki syntax was stored as plain text.
 * The function intentionally skips code blocks and preserves all existing text styles.
 */
export function hydrateWikiLinksInBlocks<T>(blocks: T[]): T[] {
  const transformInlineContent = (content: unknown): unknown => {
    if (!Array.isArray(content)) return content;
    return content.flatMap((item) => {
      if (!item || typeof item !== "object") return [item];
      const linkItem = item as { type?: string; href?: string };
      if (linkItem.type === "link" && linkItem.href?.startsWith(LEGACY_WIKI_LINK_PREFIX)) {
        return [{
          ...linkItem,
          href: wikiLinkHref(
            decodeWikiLinkTarget(linkItem.href.slice(LEGACY_WIKI_LINK_PREFIX.length)),
          ),
        }];
      }
      const textItem = item as { type?: string; text?: string; styles?: unknown };
      if (textItem.type !== "text" || !textItem.text?.includes("[[")) return [item];
      if (
        textItem.styles
        && typeof textItem.styles === "object"
        && "code" in textItem.styles
        && (textItem.styles as { code?: boolean }).code
      ) {
        return [item];
      }

      const result: unknown[] = [];
      let cursor = 0;
      for (const match of textItem.text.matchAll(WIKI_LINK)) {
        const start = match.index ?? 0;
        if (start > cursor) {
          result.push({ ...textItem, text: textItem.text.slice(cursor, start) });
        }
        const target = match[1].trim();
        if (target) {
          const display = match[2]?.trim() || target.split("#", 1)[0].trim() || target;
          result.push({
            type: "link",
            href: wikiLinkHref(target),
            content: [{ type: "text", text: display, styles: textItem.styles ?? {} }],
          });
        } else {
          result.push({ ...textItem, text: match[0] });
        }
        cursor = start + match[0].length;
      }
      if (cursor < textItem.text.length) {
        result.push({ ...textItem, text: textItem.text.slice(cursor) });
      }
      return result.length > 0 ? result : [item];
    });
  };

  const transformBlock = (value: unknown): unknown => {
    if (!value || typeof value !== "object") return value;
    const block = value as { type?: string; content?: unknown; children?: unknown[] };
    if (block.type === "codeBlock") return block;
    return {
      ...block,
      content: transformInlineContent(block.content),
      children: Array.isArray(block.children) ? block.children.map(transformBlock) : block.children,
    };
  };

  return blocks.map(transformBlock) as T[];
}
