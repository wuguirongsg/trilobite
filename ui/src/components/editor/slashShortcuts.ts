export type SlashShortcuts = {
  md?: string;
  slash?: string;
};

type ShortcutRule = {
  /** Match against normalized title or any alias */
  match: (title: string, aliases: string[]) => boolean;
  shortcuts: SlashShortcuts;
};

function norm(s: string): string {
  return s.trim().toLowerCase();
}

function titleIs(title: string, ...candidates: string[]): boolean {
  const t = norm(title);
  return candidates.some((c) => norm(c) === t);
}

function titleIncludes(title: string, ...parts: string[]): boolean {
  const t = norm(title);
  return parts.some((p) => t.includes(norm(p)));
}

function hasAlias(aliases: string[], ...candidates: string[]): boolean {
  const set = new Set(aliases.map(norm));
  return candidates.some((c) => set.has(norm(c)));
}

function isToggleHeadingTitle(title: string): boolean {
  return /Toggle Heading|可折叠[一二三]级标题/.test(title);
}

/** Plain Hn only — toggle headings share h1/h2 aliases and must not match here. */
function isPlainHeading(
  title: string,
  aliases: string[],
  titles: string[],
  aliasKeys: string[],
): boolean {
  if (isToggleHeadingTitle(title)) return false;
  return titleIs(title, ...titles) || hasAlias(aliases, ...aliasKeys);
}

const RULES: ShortcutRule[] = [
  {
    match: (t, a) =>
      isPlainHeading(t, a, ["Heading 1", "一级标题"], ["h1", "heading1"]),
    shortcuts: { md: "#", slash: "/h1" },
  },
  {
    match: (t, a) =>
      isPlainHeading(t, a, ["Heading 2", "二级标题"], ["h2", "heading2"]),
    shortcuts: { md: "##", slash: "/h2" },
  },
  {
    match: (t, a) =>
      isPlainHeading(t, a, ["Heading 3", "三级标题"], ["h3", "heading3"]),
    shortcuts: { md: "###", slash: "/h3" },
  },
  {
    match: (t, a) =>
      isPlainHeading(t, a, ["Heading 4", "四级标题"], ["h4", "heading4"]),
    shortcuts: { md: "####", slash: "/h4" },
  },
  {
    match: (t, a) =>
      isPlainHeading(t, a, ["Heading 5", "五级标题"], ["h5", "heading5"]),
    shortcuts: { md: "#####", slash: "/h5" },
  },
  {
    match: (t, a) =>
      isPlainHeading(t, a, ["Heading 6", "六级标题"], ["h6", "heading6"]),
    shortcuts: { md: "######", slash: "/h6" },
  },
  {
    match: (t) =>
      titleIs(t, "Toggle Heading 1", "可折叠一级标题"),
    shortcuts: { slash: "/toggle-h1" },
  },
  {
    match: (t) =>
      titleIs(t, "Toggle Heading 2", "可折叠二级标题"),
    shortcuts: { slash: "/toggle-h2" },
  },
  {
    match: (t) =>
      titleIs(t, "Toggle Heading 3", "可折叠三级标题"),
    shortcuts: { slash: "/toggle-h3" },
  },
  {
    match: (t, a) =>
      titleIs(t, "Paragraph", "段落") || hasAlias(a, "p", "paragraph"),
    shortcuts: { slash: "/p" },
  },
  {
    match: (t, a) =>
      titleIs(t, "Quote", "引用") || hasAlias(a, "quote", "blockquote", "bq"),
    shortcuts: { md: ">", slash: "/quote" },
  },
  {
    // Avoid bare "ul"/"li"/"list" — shared across list types in BlockNote locales.
    match: (t, a) =>
      titleIs(t, "Bullet List", "无序列表") ||
      hasAlias(a, "bullet list", "bulletlist", "无序列表"),
    shortcuts: { md: "-", slash: "/ul" },
  },
  {
    match: (t, a) =>
      titleIs(t, "Numbered List", "有序列表") ||
      hasAlias(a, "numbered list", "numberedlist", "有序列表", "ol"),
    shortcuts: { md: "1.", slash: "/ol" },
  },
  {
    match: (t, a) =>
      titleIs(t, "Check List", "检查清单") ||
      hasAlias(a, "checklist", "check list", "检查清单", "勾选列表", "todo"),
    shortcuts: { md: "[]", slash: "/todo" },
  },
  {
    match: (t, a) =>
      titleIs(t, "Toggle List", "可折叠列表") ||
      hasAlias(a, "toggle list", "togglelist", "折叠列表", "可折叠列表"),
    shortcuts: { slash: "/toggle" },
  },
  {
    match: (t, a) =>
      titleIs(t, "Code Block", "代码块") ||
      hasAlias(a, "code", "pre", "代码"),
    shortcuts: { md: "```", slash: "/code" },
  },
  {
    match: (t, a) =>
      titleIs(t, "Page Break", "分页符", "分隔线", "Horizontal Rule") ||
      hasAlias(a, "hr", "divider", "---"),
    shortcuts: { md: "---", slash: "/hr" },
  },
  {
    match: (t, a) => titleIs(t, "Table", "表格") || hasAlias(a, "table"),
    shortcuts: { slash: "/table" },
  },
  {
    match: (t, a) =>
      titleIs(t, "Image", "图片") || hasAlias(a, "image", "img", "picture"),
    shortcuts: { slash: "/image" },
  },
  {
    match: (t, a) => titleIs(t, "File", "文件") || hasAlias(a, "file"),
    shortcuts: { slash: "/file" },
  },
  {
    match: (t, a) =>
      titleIncludes(t, "mermaid") || hasAlias(a, "mermaid"),
    shortcuts: { slash: "/mermaid" },
  },
  {
    match: (t, a) =>
      (titleIncludes(t, "d2") && !titleIncludes(t, "heading")) ||
      hasAlias(a, "d2"),
    shortcuts: { slash: "/d2" },
  },
  {
    match: (t, a) =>
      titleIncludes(t, "math") ||
      titleIncludes(t, "公式") ||
      hasAlias(a, "math", "latex", "katex"),
    shortcuts: { slash: "/math" },
  },
  {
    match: (t, a) =>
      titleIs(t, "Video", "视频") || hasAlias(a, "video", "mp4"),
    shortcuts: { slash: "/video" },
  },
  {
    match: (t, a) =>
      titleIncludes(t, "excalidraw") || hasAlias(a, "excalidraw"),
    shortcuts: { slash: "/excalidraw" },
  },
  {
    match: (t, a) => titleIs(t, "Map", "地图") || hasAlias(a, "map", "地图"),
    shortcuts: { slash: "/map" },
  },
  {
    match: (t, a) =>
      titleIncludes(t, "两列") ||
      titleIncludes(t, "two column") ||
      hasAlias(a, "2col", "two columns"),
    shortcuts: { slash: "/2col" },
  },
  {
    match: (t, a) =>
      titleIncludes(t, "三列") ||
      titleIncludes(t, "three column") ||
      hasAlias(a, "3col", "three columns"),
    shortcuts: { slash: "/3col" },
  },
  {
    match: (t, a) =>
      titleIncludes(t, "注释") ||
      titleIncludes(t, "comment") ||
      hasAlias(a, "comment", "注释"),
    shortcuts: { slash: "/comment" },
  },
  {
    match: (t, a) =>
      titleIncludes(t, "sql") ||
      titleIncludes(t, "数据查询") ||
      hasAlias(a, "sql", "query", "数据查询"),
    shortcuts: { slash: "/sql" },
  },
];

export function resolveShortcuts(
  title: string,
  aliases: string[] = [],
): SlashShortcuts | undefined {
  for (const rule of RULES) {
    if (rule.match(title, aliases)) return rule.shortcuts;
  }
  return undefined;
}

export function attachShortcuts<T extends { title: string; aliases?: string[] }>(
  items: T[],
): Array<T & { shortcuts?: SlashShortcuts }> {
  return items.map((item) => {
    const shortcuts = resolveShortcuts(item.title, item.aliases ?? []);
    return shortcuts ? { ...item, shortcuts } : { ...item };
  });
}

export function formatShortcutBadges(
  shortcuts?: SlashShortcuts,
): string | null {
  if (!shortcuts) return null;
  const parts = [shortcuts.md, shortcuts.slash].filter(
    (p): p is string => Boolean(p),
  );
  return parts.length ? parts.join(" · ") : null;
}
