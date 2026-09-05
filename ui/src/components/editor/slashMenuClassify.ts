/** Items that belong in the「副标题」flyout: H4–H6 + toggle headings (not toggle list). */
export function isHeadingSubmenuItem(title: string): boolean {
  if (/Heading [456]|[四五六]级标题/.test(title)) return true;
  if (/Toggle Heading|可折叠[一二三]级标题/.test(title)) return true;
  return false;
}

export function isMediaItem(title: string, aliases: string[] = []): boolean {
  if (
    title === "Image" ||
    title === "图片" ||
    title === "File" ||
    title === "文件" ||
    title === "Map" ||
    title === "地图" ||
    title.toLowerCase().includes("excalidraw")
  ) {
    return true;
  }
  return aliases.some(
    (a) =>
      a.includes("mermaid") ||
      a.includes("d2") ||
      a.includes("math") ||
      a.includes("video") ||
      a.includes("excalidraw") ||
      a.includes("map") ||
      a.includes("地图"),
  );
}

/** Layout / writing / data blocks for「排版」flyout — never match bare「列」inside「列表」. */
export function isCustomItem(title: string, aliases: string[] = []): boolean {
  const t = title.toLowerCase();
  if (
    t.includes("column") ||
    title.includes("两列") ||
    title.includes("三列") ||
    title.includes("分栏") ||
    title.includes("数据查询") ||
    t.includes("sql")
  ) {
    return true;
  }
  return aliases.some(
    (a) =>
      a.includes("columns") ||
      a.includes("2col") ||
      a.includes("3col") ||
      a.includes("comment") ||
      a.includes("注释") ||
      a.includes("并排") ||
      a.includes("分栏") ||
      a.includes("sql") ||
      a.includes("query") ||
      a.includes("数据库") ||
      a.includes("数据查询") ||
      a.includes("两列") ||
      a.includes("三列"),
  );
}
