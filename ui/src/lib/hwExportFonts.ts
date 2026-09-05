import caveatUrl from "../assets/fonts/caveat/Caveat-VariableFont_wght.ttf?url";
import maShanZhengUrl from "../assets/fonts/ma-shan-zheng/MaShanZheng-Regular.ttf?url";
import zcoolKuaiLeUrl from "../assets/fonts/zcool-kuaile/ZCOOLKuaiLe-Regular.ttf?url";
import zcoolXiaoWeiUrl from "../assets/fonts/zcool-xiaowei/ZCOOLXiaoWei-Regular.ttf?url";

let cachedFontCss: string | null = null;

async function arrayBufferToBase64(buffer: ArrayBuffer): Promise<string> {
  const bytes = new Uint8Array(buffer);
  const chunk = 0x8000;
  let binary = "";
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

async function fontFaceRule(
  family: string,
  url: string,
  weight: string,
): Promise<string> {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`加载字体失败: ${family}`);
  const base64 = await arrayBufferToBase64(await res.arrayBuffer());
  return [
    "@font-face {",
    `  font-family: "${family}";`,
    `  src: url("data:font/ttf;base64,${base64}") format("truetype");`,
    "  font-style: normal;",
    `  font-weight: ${weight};`,
    "}",
  ].join("\n");
}

/** 将内置手写字体以 base64 @font-face 嵌入 SVG，供独立打开 / canvas 光栅化使用。 */
export async function withEmbeddedHandwritingFonts(svg: string): Promise<string> {
  if (!cachedFontCss) {
    cachedFontCss = (
      await Promise.all([
        fontFaceRule("Ma Shan Zheng", maShanZhengUrl, "400"),
        fontFaceRule("Caveat", caveatUrl, "400 700"),
        fontFaceRule("ZCOOL KuaiLe", zcoolKuaiLeUrl, "400"),
        fontFaceRule("ZCOOL XiaoWei", zcoolXiaoWeiUrl, "400"),
      ])
    ).join("\n");
  }
  const defs = `<defs><style type="text/css"><![CDATA[\n${cachedFontCss}\n]]></style></defs>`;
  if (svg.includes("<defs><style type=\"text/css\"><![CDATA[")) return svg;
  return svg.replace(/<svg([^>]*)>/, `<svg$1>${defs}`);
}
