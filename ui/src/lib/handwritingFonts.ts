export const CJK_HANDWRITING_FONT_STACK = [
  "'Ma Shan Zheng'",
  "'HanziPen SC'",
  "'翩翩体-简'",
  "'翩翩体-繁'",
  "'Hannotate SC'",
  "'手札体-简'",
  "'手札体-繁'",
  "'Xingkai SC'",
  "'行楷-简'",
  "'行楷-繁'",
  "'Wawati SC'",
  "'娃娃体-简'",
  "'娃娃体-繁'",
  "'Weibei SC'",
  "'魏碑-简'",
  "'魏碑-繁'",
  "'Libian SC'",
  "'隶变-简'",
  "'隶变-繁'",
  "'Baoli SC'",
  "'报隶-简'",
  "'Yuanti SC'",
  "'Kaiti SC'",
  "'STXingkai'",
  "'STKaiti'",
  "'STXing'",
  "'KaiTi'",
  "'楷体'",
  "'FZShuTi'",
  "'FZYaoTi'",
  "'华文行楷'",
  "'华文楷体'",
  "'方正舒体'",
  "'方正姚体'",
  "'YouYuan'",
  "'幼圆'",
  "'Bradley Hand'",
  "'Comic Sans MS'",
  "cursive",
].join(", ");

export const LATIN_HANDWRITING_FONT_STACK = [
  "'Caveat'",
  "'Bradley Hand'",
  "'Marker Felt'",
  "'Chalkboard SE'",
  "'Segoe Print'",
  "'Ink Free'",
  "'Comic Sans MS'",
  CJK_HANDWRITING_FONT_STACK,
].join(", ");

export const DEFAULT_HANDWRITING_FONT_STACK = LATIN_HANDWRITING_FONT_STACK;

export function cssFontFamily(family: string | undefined, fallback = DEFAULT_HANDWRITING_FONT_STACK): string {
  if (!family) return fallback;
  if (family.includes(",")) return family;
  return `"${family.replace(/"/g, '\\"')}", ${fallback}`;
}

export function hasCjkText(text: string | undefined): boolean {
  return /[\u3400-\u9fff]/.test(text ?? "");
}

function isLegacyHandwritingStack(family: string | undefined): boolean {
  if (!family) return true;
  return family.includes("Caveat") && family.includes("Ma Shan Zheng") && !family.includes("HanziPen");
}

export function handwritingFontFamily(family: string | undefined, text: string | undefined): string {
  if (!isLegacyHandwritingStack(family)) {
    // 显式单字体名：按文种选 fallback，避免 CJK 文字在 Ma Shan Zheng 未就绪时
    // 先掉进 Caveat 等拉丁字体，最终回退成系统黑体。
    if (family && !family.includes(",")) {
      const fallback = hasCjkText(text) ? CJK_HANDWRITING_FONT_STACK : DEFAULT_HANDWRITING_FONT_STACK;
      return cssFontFamily(family, fallback);
    }
    return cssFontFamily(family);
  }
  return hasCjkText(text) ? CJK_HANDWRITING_FONT_STACK : DEFAULT_HANDWRITING_FONT_STACK;
}

/** 内置手写字体（随前端打包，不依赖系统安装）。 */
export const BUNDLED_HANDWRITING_FONTS = ["Ma Shan Zheng", "Caveat", "ZCOOL KuaiLe", "ZCOOL XiaoWei"] as const;

/**
 * 等待内置手写字体就绪。WKWebView 中 SVG foreignObject 在 @font-face 仍 swap
 * 时可能定格在 fallback，字体加载完成后需触发一次重渲染。
 */
export function whenHandwritingFontsReady(): Promise<void> {
  if (typeof document === "undefined" || !document.fonts) {
    return Promise.resolve();
  }
  return Promise.all(
    BUNDLED_HANDWRITING_FONTS.map((family) => document.fonts.load(`16px "${family}"`)),
  ).then(() => document.fonts.ready).then(() => undefined);
}
