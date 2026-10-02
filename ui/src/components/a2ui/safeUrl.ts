/** 外链安全闸门：只放行公开的 http/https 地址。
 *
 * 与 sidecar 校验器的 `url` 属性类型同源（协议白名单、必须是含点的公网域名、
 * 禁止 userinfo / 字面 IP / 本地后缀）。前端再留一道是纵深防御：旧快照、手写 JSON
 * 或将来绕过校验的数据同样会走到渲染层，而 `javascript:` 之类不能只在后端拦。
 *
 * 本函数原本私有在 `components/editorial.tsx` 里；EntityItem / Link 也要用它，
 * 于是抽出来共用——安全相关的判断不适合复制多份。
 */
export function safeWebUrl(value: unknown): string {
  if (typeof value !== "string" || /\s/.test(value)) return "";
  try {
    const parsed = new URL(value);
    if (
      !(
        ["http:", "https:"].includes(parsed.protocol) &&
        parsed.hostname.includes(".") &&
        ![".local", ".localhost", ".internal"].some((suffix) => parsed.hostname.endsWith(suffix)) &&
        !/^\d+(?:\.\d+){3}$/.test(parsed.hostname) &&
        !parsed.username &&
        !parsed.password
      )
    ) {
      return "";
    }
    return parsed.href;
  } catch {
    return "";
  }
}
