/**
 * HTML 预览（REQ-209）的纯函数部分，便于单测：把当前编辑器草稿包装成 srcdoc，
 * 并尽量把相对引用指向文件所在目录。
 */

/** 把 asset 协议 URL 收敛成它所在目录的 URL（保留尾部斜杠）；不可解析时返回 null。 */
export function assetDirectoryUrl(assetUrl: string): string | null {
  try {
    const url = new URL(assetUrl);
    const cut = url.pathname.lastIndexOf("/");
    url.pathname = cut >= 0 ? url.pathname.slice(0, cut + 1) : "/";
    url.search = "";
    url.hash = "";
    return url.toString();
  } catch {
    return null;
  }
}

function escapeAttribute(value: string): string {
  return value
    .replace(/&/g, "&amp;")
    .replace(/"/g, "&quot;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

/**
 * 未保存草稿走 srcdoc 时没有真实文件 URL，相对路径会失效。
 * 若已知所在目录，注入 <base> 让同级样式/脚本/图片仍能解析；
 * 没有目录时原样返回，不猜测路径。
 */
export function buildDraftDocument(html: string, baseHref: string | null): string {
  if (!baseHref) return html;
  const tag = `<base href="${escapeAttribute(baseHref)}">`;
  const head = /<head(\s[^>]*)?>/i.exec(html);
  if (head) {
    const at = head.index + head[0].length;
    return `${html.slice(0, at)}${tag}${html.slice(at)}`;
  }
  return `${tag}${html}`;
}
