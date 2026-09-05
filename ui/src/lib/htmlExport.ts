import {
  renderDiagram,
  renderDiagramForExport,
  sanitizeMermaidForExport,
} from "./blocks/MermaidBlock";
import { renderD2ForExport } from "./blocks/D2Block";
import { sqlQueryFenceToExportMarkdown } from "./blocks/SqlQueryBlock";
import { renderPluginSnapshotsInBody } from "./plugin";

// btoa 只支持 Latin-1，中文节点标签需先 encodeURIComponent → unescape 转换
function svgToDataUri(svg: string): string {
  return "data:image/svg+xml;base64," + btoa(unescape(encodeURIComponent(svg)));
}

async function svgToPngDataUri(svg: string): Promise<string> {
  const parsed = new DOMParser().parseFromString(svg, "image/svg+xml").documentElement;
  if (parsed.querySelector("parsererror")) {
    throw new Error("Invalid SVG from Mermaid");
  }
  const viewBox = parsed.getAttribute("viewBox")?.trim().split(/[ ,]+/).map(Number);
  const numericLength = (value: string | null) => {
    if (!value || value.includes("%")) return 0;
    const parsedValue = Number.parseFloat(value);
    return Number.isFinite(parsedValue) && parsedValue > 0 ? parsedValue : 0;
  };
  const viewBoxWidth = viewBox?.length === 4 && Number.isFinite(viewBox[2]) ? viewBox[2] : 0;
  const viewBoxHeight = viewBox?.length === 4 && Number.isFinite(viewBox[3]) ? viewBox[3] : 0;
  const sourceWidth = viewBoxWidth || numericLength(parsed.getAttribute("width")) || 800;
  const sourceHeight = viewBoxHeight || numericLength(parsed.getAttribute("height")) || 450;
  const scale = Math.min(2, 1600 / Math.max(sourceWidth, 1));
  const width = Math.max(1, Math.round(sourceWidth * scale));
  const height = Math.max(1, Math.round(sourceHeight * scale));

  // 确保根 svg 有明确尺寸，便于 canvas 绘制
  parsed.setAttribute("width", String(sourceWidth));
  parsed.setAttribute("height", String(sourceHeight));
  if (!parsed.getAttribute("xmlns")) {
    parsed.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  }
  // xhtml foreignObject 需要 xmlns
  parsed.querySelectorAll("foreignObject").forEach((fo) => {
    const first = fo.firstElementChild;
    if (first && !first.getAttribute("xmlns")) {
      first.setAttribute("xmlns", "http://www.w3.org/1999/xhtml");
    }
  });
  const normalizedSvg = new XMLSerializer().serializeToString(parsed);

  const blobUrl = URL.createObjectURL(
    new Blob([normalizedSvg], { type: "image/svg+xml;charset=utf-8" })
  );
  try {
    const image = new Image();
    await new Promise<void>((resolve, reject) => {
      image.onload = () => resolve();
      image.onerror = () => reject(new Error("SVG snapshot could not be loaded"));
      image.src = blobUrl;
    });
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    if (!ctx) throw new Error("Canvas 2D context is unavailable");
    // 白底，避免透明图在 PDF 中发黑
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, width, height);
    ctx.drawImage(image, 0, 0, width, height);
    return canvas.toDataURL("image/png");
  } finally {
    URL.revokeObjectURL(blobUrl);
  }
}

/**
 * 挂载到 DOM 后再栅格化（部分 WebView 对未挂载 SVG 的 Image 解码更挑剔）。
 */
async function svgToPngDataUriViaDom(svg: string): Promise<string> {
  const host = document.createElement("div");
  host.setAttribute("aria-hidden", "true");
  host.style.cssText =
    "position:fixed;left:-10000px;top:0;background:#ffffff;pointer-events:none;z-index:-1;";
  host.innerHTML = svg;
  document.body.appendChild(host);
  try {
    const svgEl = host.querySelector("svg");
    if (!svgEl) throw new Error("mounted SVG missing");
    await new Promise<void>((r) => requestAnimationFrame(() => requestAnimationFrame(() => r())));
    return await svgToPngDataUri(new XMLSerializer().serializeToString(svgEl));
  } finally {
    host.remove();
  }
}

async function renderMermaidPngForExport(code: string): Promise<string> {
  const variants = [sanitizeMermaidForExport(code), code];
  let lastError: unknown;

  // 优先：去 HTML + 无 foreignObject → canvas 最稳
  for (const variant of variants) {
    try {
      const svg = await renderDiagramForExport(variant);
      try {
        return await svgToPngDataUri(svg);
      } catch {
        return await svgToPngDataUriViaDom(svg);
      }
    } catch (e) {
      lastError = e;
    }
  }

  // 回退：编辑器同款渲染（允许 <br>），再尝试栅格化
  try {
    const svg = await renderDiagram(code, "neutral", "classic", false);
    try {
      return await svgToPngDataUriViaDom(svg);
    } catch {
      return await svgToPngDataUri(svg);
    }
  } catch (e) {
    lastError = e;
  }

  throw lastError instanceof Error ? lastError : new Error(String(lastError));
}

async function rasterizeDiagramSnapshots(body: string): Promise<string> {
  const diagramRe = /<div class="diagram-svg[^"]*"[^>]*>\s*(<svg[\s\S]*?<\/svg>)\s*<\/div>/g;
  const replacements: Replacement[] = [];
  for (const match of body.matchAll(diagramRe)) {
    try {
      const png = await svgToPngDataUri(match[1]);
      replacements.push({
        start: match.index!,
        end: match.index! + match[0].length,
        html: `<div class="diagram-image"><img src="${png}" alt="Diagram"></div>`,
      });
    } catch {
      try {
        const png = await svgToPngDataUriViaDom(match[1]);
        replacements.push({
          start: match.index!,
          end: match.index! + match[0].length,
          html: `<div class="diagram-image"><img src="${png}" alt="Diagram"></div>`,
        });
      } catch {
        // Keep the SVG snapshot; HTML/PDF export can still render it.
      }
    }
  }
  replacements.sort((a, b) => b.start - a.start);
  let result = body;
  for (const replacement of replacements) {
    result =
      result.slice(0, replacement.start) +
      replacement.html +
      result.slice(replacement.end);
  }
  return result;
}

interface Replacement {
  start: number;
  end: number;
  html: string;
}

/**
 * Pre-renders Mermaid, D2, and Excalidraw blocks in a note's markdown body to SVG/PNG,
 * replacing their code fences / comments with inline images.
 * Failures fall back silently (original fence or placeholder stays).
 */
export async function preRenderDiagramsInBody(
  body: string,
  blocknoteContent?: string | null,
  target: "html" | "docx" | "latex" = "html",
): Promise<string> {
  const replacements: Replacement[] = [];
  const rasterTarget = target === "docx" || target === "latex";

  // ── Mermaid ──────────────────────────────────────────────────────────────
  // 允许 \r\n、以及 ```mermaid 后带空格
  const mermaidRe = /^```mermaid[^\n]*\r?\n([\s\S]*?)\r?\n```/gm;
  for (const m of body.matchAll(mermaidRe)) {
    const code = m[1];
    try {
      if (rasterTarget) {
        const png = await renderMermaidPngForExport(code);
        // Markdown 图片：下游 Pandoc / LaTeX 预处理更稳
        replacements.push({
          start: m.index!,
          end: m.index! + m[0].length,
          html: `\n\n![diagram](${png})\n\n`,
        });
      } else {
        const svg = await renderDiagram(code, "neutral", "classic", false);
        replacements.push({
          start: m.index!,
          end: m.index! + m[0].length,
          html: `\n\n<div class="diagram-svg mermaid-svg">${svg}</div>\n\n`,
        });
      }
    } catch (err) {
      console.warn("[export] mermaid render failed, keeping code fence", err);
    }
  }

  // ── D2 ───────────────────────────────────────────────────────────────────
  const d2Re = /^```d2[^\n]*\r?\n([\s\S]*?)\r?\n```/gm;
  for (const m of body.matchAll(d2Re)) {
    const code = m[1];
    try {
      const svg = await renderD2ForExport(code);
      if (svg) {
        if (rasterTarget) {
          let png: string;
          try {
            png = await svgToPngDataUri(svg);
          } catch {
            png = await svgToPngDataUriViaDom(svg);
          }
          replacements.push({
            start: m.index!,
            end: m.index! + m[0].length,
            html: `\n\n![diagram](${png})\n\n`,
          });
        } else {
          const dataUri = svgToDataUri(svg);
          replacements.push({
            start: m.index!,
            end: m.index! + m[0].length,
            html: `\n\n<div class="diagram-svg d2-svg"><img src="${dataUri}" style="max-width:100%;height:auto;display:block" alt="D2 diagram"></div>\n\n`,
          });
        }
      }
    } catch (err) {
      console.warn("[export] d2 render failed, keeping code fence", err);
    }
  }

  // ── SQL Query → GFM table (or SQL fence fallback) ────────────────────────
  const sqlQueryRe = /^```sql-query[^\n]*\r?\n([\s\S]*?)\r?\n```/gm;
  for (const m of body.matchAll(sqlQueryRe)) {
    replacements.push({
      start: m.index!,
      end: m.index! + m[0].length,
      html: `\n\n${sqlQueryFenceToExportMarkdown(m[1])}\n\n`,
    });
  }

  // Apply replacements from last to first so indices don't shift
  replacements.sort((a, b) => b.start - a.start);
  let result = body;
  for (const r of replacements) {
    result = result.slice(0, r.start) + r.html + result.slice(r.end);
  }

  result = await renderPluginSnapshotsInBody(result, blocknoteContent, { theme: "light" });
  // docx / latex：把残留 SVG 图表容器栅格化为 PNG
  if (rasterTarget) {
    result = await rasterizeDiagramSnapshots(result);
  }
  return result;
}
