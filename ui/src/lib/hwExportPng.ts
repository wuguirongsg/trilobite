import {
  annotationToSvg,
  inlineSvgImages,
  paintAnnotationTextLayer,
  primaryFontFamily,
} from "./annotations";
import { whenHandwritingFontsReady } from "./handwritingFonts";
import type { AnnotationDocument } from "../types";

function loadImage(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error("failed to load export image"));
    img.src = src;
  });
}

async function preloadFonts(doc: AnnotationDocument): Promise<void> {
  await whenHandwritingFontsReady();
  if (!document.fonts) return;
  const families = new Set<string>();
  for (const s of doc.strokes) {
    if (s.tool !== "plaintext" && s.tool !== "text" && s.tool !== "table") continue;
    families.add(primaryFontFamily(s.fontFamily, s.text ?? JSON.stringify(s.tableData ?? "")));
  }
  // 触发 WebKit 按需激活系统字体（如娃娃体）
  const probe = document.createElement("div");
  probe.style.cssText =
    "position:fixed;left:-99999px;top:0;opacity:0;pointer-events:none;white-space:nowrap;";
  probe.textContent = "永Aa字体";
  document.body.appendChild(probe);
  try {
    await Promise.all(
      [...families].map(async (family) => {
        probe.style.fontFamily = `"${family}", "Ma Shan Zheng", sans-serif`;
        await document.fonts.load(`72px "${family}"`, "永Aa");
        await document.fonts.load(`72px "${family}"`, "永");
      }),
    );
    await document.fonts.ready;
    await new Promise((r) => setTimeout(r, 80));
  } finally {
    probe.remove();
  }
}

/**
 * PNG 导出：SVG 底图（形状/便利贴底色/图片）+ 页面 canvas fillText（系统/内置字体）。
 *
 * 不用 html-to-image：Tauri WKWebView ≈ Safari，foreignObject 截图经常整张空白。
 * canvas 可直接用已加载的 @font-face 与系统字体，比 SVG-as-image 可靠。
 */
export async function annotationDocToPngBytes(
  doc: AnnotationDocument,
  resolveImage: (src: string) => Promise<string | null>,
): Promise<Uint8Array> {
  await preloadFonts(doc);

  const width = Math.max(1, Math.round(doc.canvas.base_width));
  const height = Math.max(1, Math.round(doc.canvas.content_height));
  const scale = Math.max(2, Math.min(3, window.devicePixelRatio || 2));

  let shapesSvg = annotationToSvg(doc, { omitText: true });
  shapesSvg = await inlineSvgImages(shapesSvg, resolveImage);

  const blob = new Blob([shapesSvg], { type: "image/svg+xml;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  try {
    const img = await loadImage(url);
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(width * scale));
    canvas.height = Math.max(1, Math.round(height * scale));
    const ctx = canvas.getContext("2d");
    if (!ctx) throw new Error("canvas 2d unavailable");

    ctx.setTransform(scale, 0, 0, scale, 0, 0);
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, width, height);
    ctx.drawImage(img, 0, 0, width, height);
    paintAnnotationTextLayer(ctx, doc);

    const out = await new Promise<Blob>((resolve, reject) => {
      canvas.toBlob(
        (b) => (b ? resolve(b) : reject(new Error("toBlob failed"))),
        "image/png",
      );
    });
    return new Uint8Array(await out.arrayBuffer());
  } finally {
    URL.revokeObjectURL(url);
  }
}
