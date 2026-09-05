import { getStroke } from "perfect-freehand";
import type { AnnotationBox, AnnotationDocument, AnnotationStroke } from "../types";
import { handwritingFontFamily } from "./handwritingFonts";

const TEXT_ENCODER = new TextEncoder();

function stableValue(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(stableValue);
  if (value && typeof value === "object") {
    return Object.keys(value as Record<string, unknown>)
      .filter((key) => !["id"].includes(key))
      .sort()
      .reduce<Record<string, unknown>>((acc, key) => {
        acc[key] = stableValue((value as Record<string, unknown>)[key]);
        return acc;
      }, {});
  }
  return value;
}

export async function hashAnnotationContent(blocks: unknown[]): Promise<string> {
  const canonical = JSON.stringify(stableValue(blocks));
  const digest = await crypto.subtle.digest("SHA-256", TEXT_ENCODER.encode(canonical));
  const hex = Array.from(new Uint8Array(digest))
    .map((byte) => byte.toString(16).padStart(2, "0"))
    .join("");
  return `sha256:${hex}`;
}

export function createAnnotationId(): string {
  if (typeof crypto.randomUUID === "function") {
    return `ann-${crypto.randomUUID().slice(0, 18)}`;
  }
  return `ann-${Date.now().toString(36)}`;
}

export function pointsToPath(points: AnnotationStroke["points"]): string {
  if (points.length === 0) return "";
  if (points.length === 1) {
    const point = points[0];
    return `M ${point.x.toFixed(1)} ${point.y.toFixed(1)} l 0.1 0`;
  }
  const [first, ...rest] = points;
  return [
    `M ${first.x.toFixed(1)} ${first.y.toFixed(1)}`,
    ...rest.map((point) => `L ${point.x.toFixed(1)} ${point.y.toFixed(1)}`),
  ].join(" ");
}

function freehandOutlineToPath(outline: number[][]): string {
  if (outline.length < 2) return "";
  const d: (string | number)[] = ["M", ...outline[0], "Q"];
  for (let i = 0; i < outline.length; i++) {
    const [x0, y0] = outline[i];
    const [x1, y1] = outline[(i + 1) % outline.length];
    d.push(x0, y0, (x0 + x1) / 2, (y0 + y1) / 2);
  }
  d.push("Z");
  return d.join(" ");
}

export interface FreehandOptions {
  thinning?: number;
  smoothing?: number;
  streamline?: number;
}

export function freehandStrokePath(stroke: AnnotationStroke, opts?: FreehandOptions): string {
  if (stroke.points.length === 0) return "";
  const hasRealPressure = stroke.points.some((p) => p.p !== 0.5);
  const inputPoints = stroke.points.map((p) => [p.x, p.y, p.p] as [number, number, number]);
  const isHighlighter = stroke.tool === "highlighter";
  const outline = getStroke(inputPoints, {
    size: stroke.width,
    thinning: isHighlighter ? 0.05 : (opts?.thinning ?? 0.82),
    smoothing: opts?.smoothing ?? 0.5,
    streamline: opts?.streamline ?? 0.4,
    easing: (t) => Math.sin((t * Math.PI) / 2),
    simulatePressure: !hasRealPressure,
    last: true,
  });
  return freehandOutlineToPath(outline);
}

export function strokeDasharray(stroke: AnnotationStroke): string | undefined {
  if (stroke.lineStyle !== "dashed") return undefined;
  return `${Math.max(6, stroke.width * 2).toFixed(1)} ${Math.max(4, stroke.width * 1.5).toFixed(1)}`;
}

export function catmullRomPath(points: AnnotationStroke["points"]): string {
  if (points.length === 0) return "";
  if (points.length === 1) return `M ${points[0].x.toFixed(1)} ${points[0].y.toFixed(1)} l 0.1 0`;
  if (points.length === 2) {
    return `M ${points[0].x.toFixed(1)} ${points[0].y.toFixed(1)} L ${points[1].x.toFixed(1)} ${points[1].y.toFixed(1)}`;
  }
  // Duplicate endpoints so the curve passes through all anchor points
  const pts = [points[0], ...points, points[points.length - 1]];
  const parts = [`M ${pts[1].x.toFixed(1)} ${pts[1].y.toFixed(1)}`];
  for (let i = 1; i < pts.length - 2; i++) {
    const p0 = pts[i - 1], p1 = pts[i], p2 = pts[i + 1], p3 = pts[i + 2];
    const cp1x = p1.x + (p2.x - p0.x) / 6;
    const cp1y = p1.y + (p2.y - p0.y) / 6;
    const cp2x = p2.x - (p3.x - p1.x) / 6;
    const cp2y = p2.y - (p3.y - p1.y) / 6;
    parts.push(`C ${cp1x.toFixed(1)} ${cp1y.toFixed(1)},${cp2x.toFixed(1)} ${cp2y.toFixed(1)},${p2.x.toFixed(1)} ${p2.y.toFixed(1)}`);
  }
  return parts.join(" ");
}

function wavePathBetween(
  x1: number,
  y1: number,
  x2: number,
  y2: number,
  amplitude: number,
  wavelength: number,
  includeMove: boolean,
): string {
  const dx = x2 - x1;
  const dy = y2 - y1;
  const length = Math.hypot(dx, dy);
  if (length <= 0.1) return includeMove ? `M ${x1.toFixed(1)} ${y1.toFixed(1)}` : "";
  const segments = Math.max(8, Math.ceil(length / 6));
  const nx = -dy / length;
  const ny = dx / length;
  const commands: string[] = [];
  for (let index = 0; index <= segments; index += 1) {
    const t = index / segments;
    const phase = (t * length / wavelength) * Math.PI * 2;
    const offset = Math.sin(phase) * amplitude;
    const x = x1 + dx * t + nx * offset;
    const y = y1 + dy * t + ny * offset;
    commands.push(`${index === 0 && includeMove ? "M" : "L"} ${x.toFixed(1)} ${y.toFixed(1)}`);
  }
  return commands.join(" ");
}

export function wavyLinePath(stroke: AnnotationStroke): string {
  const [start, end = start] = stroke.points;
  if (!start) return "";
  return wavePathBetween(
    start.x,
    start.y,
    end.x,
    end.y,
    Math.max(2, stroke.width * 0.9),
    Math.max(12, stroke.width * 5),
    true,
  );
}

export function wavyRectanglePath(stroke: AnnotationStroke): string {
  const [start, end = start] = stroke.points;
  if (!start) return "";
  const left = Math.min(start.x, end.x);
  const right = Math.max(start.x, end.x);
  const top = Math.min(start.y, end.y);
  const bottom = Math.max(start.y, end.y);
  const amplitude = Math.max(2, stroke.width * 0.75);
  const wavelength = Math.max(12, stroke.width * 5);
  return [
    wavePathBetween(left, top, right, top, amplitude, wavelength, true),
    wavePathBetween(right, top, right, bottom, amplitude, wavelength, false),
    wavePathBetween(right, bottom, left, bottom, amplitude, wavelength, false),
    wavePathBetween(left, bottom, left, top, amplitude, wavelength, false),
    "Z",
  ].join(" ");
}

export function wavyEllipsePath(stroke: AnnotationStroke): string {
  const [start, end = start] = stroke.points;
  if (!start) return "";
  const cx = (start.x + end.x) / 2;
  const cy = (start.y + end.y) / 2;
  const rx = Math.abs(end.x - start.x) / 2;
  const ry = Math.abs(end.y - start.y) / 2;
  if (rx <= 0.1 || ry <= 0.1) return "";
  const circumference = Math.PI * 2 * Math.sqrt((rx * rx + ry * ry) / 2);
  const segments = Math.max(36, Math.ceil(circumference / 5));
  const waveCount = Math.max(8, Math.round(circumference / Math.max(12, stroke.width * 5)));
  const amplitude = Math.max(2, stroke.width * 0.75);
  const commands: string[] = [];
  for (let index = 0; index <= segments; index += 1) {
    const angle = (index / segments) * Math.PI * 2;
    const offset = Math.sin(angle * waveCount) * amplitude;
    const x = cx + (rx + offset) * Math.cos(angle);
    const y = cy + (ry + offset) * Math.sin(angle);
    commands.push(`${index === 0 ? "M" : "L"} ${x.toFixed(1)} ${y.toFixed(1)}`);
  }
  commands.push("Z");
  return commands.join(" ");
}

function shapeStrokeAttrs(stroke: AnnotationStroke): string {
  const dasharray = strokeDasharray(stroke);
  return dasharray ? ` stroke-dasharray="${dasharray}"` : "";
}

function borderDashAttr(borderStyle: AnnotationStroke["borderStyle"]): string {
  if (borderStyle === "dashed") return ' stroke-dasharray="5 5"';
  if (borderStyle === "dotted") return ' stroke-dasharray="2 2"';
  return "";
}

function shapeFillAndStroke(stroke: AnnotationStroke): {
  fill: string;
  strokeVal: string;
  strokeWidth: number;
  strokeDash: string;
  patternEl: string;
} {
  const borderStyle = stroke.borderStyle ?? "solid";
  const bgStyle = stroke.backgroundStyle ?? "none";
  const bgColor = stroke.backgroundColor ?? "#ffe77a";
  const strokeVal = borderStyle === "none"
    ? "none"
    : escapeXml(stroke.borderColor ?? stroke.color);
  const strokeWidth = borderStyle === "none" ? 0 : (stroke.borderWidth ?? stroke.width);
  const strokeDash = borderDashAttr(borderStyle);

  let fill = "none";
  let patternEl = "";
  if (bgStyle === "solid") {
    fill = escapeXml(bgColor);
  } else if (bgStyle === "grid") {
    fill = `url(#ann-grid-${stroke.id})`;
    patternEl = `<pattern id="ann-grid-${stroke.id}" width="8" height="8" patternUnits="userSpaceOnUse"><path d="M 8 0 L 0 0 0 8" fill="none" stroke="${escapeXml(bgColor)}" stroke-width="0.5"/></pattern>`;
  } else if (bgStyle === "slash") {
    fill = `url(#ann-slash-${stroke.id})`;
    patternEl = `<pattern id="ann-slash-${stroke.id}" width="10" height="10" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="10" stroke="${escapeXml(bgColor)}" stroke-width="1.5"/></pattern>`;
  }
  return { fill, strokeVal, strokeWidth, strokeDash, patternEl };
}

function centeredTextLines(
  text: string,
  box: AnnotationBox,
  fontSize: number,
  padX = 6,
): { lines: string[]; startY: number; centerX: number; lineHeight: number } {
  const lineHeight = fontSize + 6;
  const maxChars = Math.max(8, Math.floor((box.width - padX * 2) / Math.max(1, fontSize * 0.55)));
  const lines = wrapText(text, maxChars)
    .slice(0, Math.max(1, Math.floor((box.height - 4) / lineHeight)));
  const textH = lines.length * lineHeight;
  const startY = box.y + (box.height - textH) / 2 + fontSize - 2;
  const centerX = box.x + box.width / 2;
  return { lines, startY, centerX, lineHeight };
}

/** 取 stroke.fontFamily 的首个字体名（去掉引号），供 canvas 等页面上下文使用。 */
export function primaryFontFamily(fontFamily: string | undefined, text?: string): string {
  if (fontFamily) {
    const primary = fontFamily.split(",")[0]?.trim().replace(/^["']|["']$/g, "");
    if (primary) return primary;
  }
  return /[\u3400-\u9fff]/.test(text ?? "") ? "Ma Shan Zheng" : "Caveat";
}

export type StrokeSvgOptions = {
  /** PNG 导出时先画无文字底图，再在页面 canvas 上用真实系统字体补字 */
  omitText?: boolean;
};

export function strokeToSvg(stroke: AnnotationStroke, opts: StrokeSvgOptions = {}): string {
  const omitText = opts.omitText === true;
  const [start, end = start] = stroke.points;
  if (!start) return "";
  if (stroke.tool === "line") {
    if (stroke.lineStyle === "wavy") {
      const path = wavyLinePath(stroke);
      return `<path d="${escapeXml(path)}" fill="none" stroke="${escapeXml(stroke.color)}" stroke-width="${stroke.width}" stroke-opacity="${stroke.opacity}" stroke-linecap="round" stroke-linejoin="round"/>`;
    }
    return `<line x1="${start.x.toFixed(1)}" y1="${start.y.toFixed(1)}" x2="${end.x.toFixed(1)}" y2="${end.y.toFixed(1)}" stroke="${escapeXml(stroke.color)}" stroke-width="${stroke.width}" stroke-opacity="${stroke.opacity}" stroke-linecap="round"${shapeStrokeAttrs(stroke)}/>`;
  }
  if (stroke.tool === "rectangle") {
    const x = Math.min(start.x, end.x);
    const y = Math.min(start.y, end.y);
    const width = Math.abs(end.x - start.x);
    const height = Math.abs(end.y - start.y);
    if (stroke.lineStyle === "wavy") {
      const path = wavyRectanglePath(stroke);
      return `<path d="${escapeXml(path)}" fill="none" stroke="${escapeXml(stroke.color)}" stroke-width="${stroke.width}" stroke-opacity="${stroke.opacity}" stroke-linecap="round" stroke-linejoin="round"/>`;
    }
    // 手写笔记带背景/边框样式；普通批注矩形保持描边
    if (stroke.backgroundStyle || stroke.borderStyle || stroke.backgroundColor) {
      const { fill, strokeVal, strokeWidth, strokeDash, patternEl } = shapeFillAndStroke(stroke);
      const rect = `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${width.toFixed(1)}" height="${height.toFixed(1)}" fill="${fill}" stroke="${strokeVal}" stroke-width="${strokeWidth}" stroke-opacity="${stroke.opacity}" rx="8" ry="8"${strokeDash}/>`;
      if (patternEl) return `<g opacity="${stroke.opacity}"><defs>${patternEl}</defs>${rect}</g>`;
      return `<g opacity="${stroke.opacity}">${rect}</g>`;
    }
    return `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${width.toFixed(1)}" height="${height.toFixed(1)}" fill="none" stroke="${escapeXml(stroke.color)}" stroke-width="${stroke.width}" stroke-opacity="${stroke.opacity}" rx="3"${shapeStrokeAttrs(stroke)}/>`;
  }
  if (stroke.tool === "ellipse") {
    const cx = (start.x + end.x) / 2;
    const cy = (start.y + end.y) / 2;
    const rx = Math.abs(end.x - start.x) / 2;
    const ry = Math.abs(end.y - start.y) / 2;
    if (stroke.lineStyle === "wavy") {
      const path = wavyEllipsePath(stroke);
      return `<path d="${escapeXml(path)}" fill="none" stroke="${escapeXml(stroke.color)}" stroke-width="${stroke.width}" stroke-opacity="${stroke.opacity}" stroke-linecap="round" stroke-linejoin="round"/>`;
    }
    if (stroke.backgroundStyle || stroke.borderStyle || stroke.backgroundColor) {
      const { fill, strokeVal, strokeWidth, strokeDash, patternEl } = shapeFillAndStroke(stroke);
      const el = `<ellipse cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" rx="${rx.toFixed(1)}" ry="${ry.toFixed(1)}" fill="${fill}" stroke="${strokeVal}" stroke-width="${strokeWidth}" stroke-opacity="${stroke.opacity}"${strokeDash}/>`;
      if (patternEl) return `<g opacity="${stroke.opacity}"><defs>${patternEl}</defs>${el}</g>`;
      return `<g opacity="${stroke.opacity}">${el}</g>`;
    }
    return `<ellipse cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" rx="${rx.toFixed(1)}" ry="${ry.toFixed(1)}" fill="none" stroke="${escapeXml(stroke.color)}" stroke-width="${stroke.width}" stroke-opacity="${stroke.opacity}"${shapeStrokeAttrs(stroke)}/>`;
  }
  if (stroke.tool === "text") {
    const box = stroke.box ?? { x: start.x, y: start.y, width: 190, height: 104 };
    const text = stroke.text?.trim() || "文字贴纸";
    const fontSize = stroke.fontSize ?? 14;
    const fontWeight = stroke.fontWeight === "bold" ? ' font-weight="bold"' : "";
    const ff = handwritingFontFamily(stroke.fontFamily, stroke.text);
    const { lines, startY, centerX, lineHeight } = centeredTextLines(text, box, fontSize, 12);
    const tspans = lines
      .map((line, index) => `<tspan x="${centerX.toFixed(1)}" dy="${index === 0 ? 0 : lineHeight}">${escapeXml(line)}</tspan>`)
      .join("");
    const sticky = { ...stroke, backgroundStyle: stroke.backgroundStyle ?? "solid", backgroundColor: stroke.backgroundColor ?? "#ffe77a", borderStyle: stroke.borderStyle ?? "solid", borderColor: stroke.borderColor ?? "#d8b23d", borderWidth: stroke.borderWidth ?? 1 };
    const { fill, strokeVal, strokeWidth, strokeDash, patternEl } = shapeFillAndStroke(sticky);
    const rect = `<rect x="${box.x.toFixed(1)}" y="${box.y.toFixed(1)}" width="${box.width.toFixed(1)}" height="${box.height.toFixed(1)}" fill="${fill}" stroke="${strokeVal}" stroke-width="${strokeWidth}" rx="8" ry="8"${strokeDash}/>`;
    const textEl = omitText
      ? ""
      : `<text x="${centerX.toFixed(1)}" y="${startY.toFixed(1)}" fill="${escapeXml(stroke.color || "#2d2a1f")}" font-size="${fontSize}" font-family="${escapeXml(ff)}" text-anchor="middle"${fontWeight}>${tspans}</text>`;
    const defs = patternEl ? `<defs>${patternEl}</defs>` : "";
    return `<g opacity="${stroke.opacity}">${defs}${rect}${textEl}</g>`;
  }
  if (stroke.tool === "plaintext") {
    const box = stroke.box ?? { x: start.x, y: start.y, width: 160, height: 44 };
    const text = stroke.text?.trim() || "";
    if (!text) return "";
    const fontSize = stroke.fontSize ?? 20;
    const fontWeight = stroke.fontWeight === "bold" ? ' font-weight="bold"' : "";
    const ff = handwritingFontFamily(stroke.fontFamily, stroke.text);
    const { lines, startY, centerX, lineHeight } = centeredTextLines(text, box, fontSize);
    const tspans = lines
      .map((line, index) => `<tspan x="${centerX.toFixed(1)}" dy="${index === 0 ? 0 : lineHeight}">${escapeXml(line)}</tspan>`)
      .join("");
    let bg = "";
    if (stroke.backgroundStyle && stroke.backgroundStyle !== "none") {
      const { fill, strokeVal, strokeWidth, strokeDash, patternEl } = shapeFillAndStroke(stroke);
      const rect = `<rect x="${box.x.toFixed(1)}" y="${box.y.toFixed(1)}" width="${box.width.toFixed(1)}" height="${box.height.toFixed(1)}" fill="${fill}" stroke="${strokeVal}" stroke-width="${strokeWidth}" rx="4" ry="4"${strokeDash}/>`;
      bg = patternEl ? `<defs>${patternEl}</defs>${rect}` : rect;
    }
    if (omitText) return bg ? `<g opacity="${stroke.opacity}">${bg}</g>` : "";
    return `<g opacity="${stroke.opacity}">${bg}<text x="${centerX.toFixed(1)}" y="${startY.toFixed(1)}" fill="${escapeXml(stroke.color)}" font-size="${fontSize}" font-family="${escapeXml(ff)}" text-anchor="middle"${fontWeight}>${tspans}</text></g>`;
  }
  if (stroke.tool === "table") {
    const box = stroke.box ?? { x: start.x, y: start.y, width: 320, height: 180 };
    const rows = stroke.tableRows ?? 3;
    const cols = stroke.tableCols ?? 3;
    const data = stroke.tableData ?? [];
    const fontSize = stroke.fontSize ?? 14;
    const ff = handwritingFontFamily(stroke.fontFamily, JSON.stringify(data));
    const { fill, strokeVal, strokeWidth, strokeDash, patternEl } = shapeFillAndStroke({
      ...stroke,
      backgroundStyle: stroke.backgroundStyle ?? "solid",
      backgroundColor: stroke.backgroundColor ?? "#ffffff",
      borderStyle: stroke.borderStyle ?? "solid",
      borderColor: stroke.borderColor ?? stroke.color,
      borderWidth: stroke.borderWidth ?? 1,
    });
    const colW = box.width / cols;
    const rowH = box.height / rows;
    const parts: string[] = [];
    if (patternEl) parts.push(`<defs>${patternEl}</defs>`);
    parts.push(`<rect x="${box.x.toFixed(1)}" y="${box.y.toFixed(1)}" width="${box.width.toFixed(1)}" height="${box.height.toFixed(1)}" fill="${fill}" stroke="${strokeVal}" stroke-width="${strokeWidth}"${strokeDash}/>`);
    for (let r = 1; r < rows; r++) {
      const y = box.y + r * rowH;
      parts.push(`<line x1="${box.x.toFixed(1)}" y1="${y.toFixed(1)}" x2="${(box.x + box.width).toFixed(1)}" y2="${y.toFixed(1)}" stroke="${strokeVal}" stroke-width="${strokeWidth}"${strokeDash}/>`);
    }
    for (let c = 1; c < cols; c++) {
      const x = box.x + c * colW;
      parts.push(`<line x1="${x.toFixed(1)}" y1="${box.y.toFixed(1)}" x2="${x.toFixed(1)}" y2="${(box.y + box.height).toFixed(1)}" stroke="${strokeVal}" stroke-width="${strokeWidth}"${strokeDash}/>`);
    }
    if (!omitText) {
      const cellLh = fontSize + 4;
      for (let r = 0; r < rows; r++) {
        for (let c = 0; c < cols; c++) {
          const cell = String(data[r]?.[c] ?? "").trim();
          if (!cell) continue;
          const cellBox = { x: box.x + c * colW, y: box.y + r * rowH, width: colW, height: rowH };
          const { lines, startY, centerX, lineHeight } = centeredTextLines(cell, cellBox, fontSize, 4);
          const tspans = lines
            .slice(0, Math.max(1, Math.floor((rowH - 4) / cellLh)))
            .map((line, index) => `<tspan x="${centerX.toFixed(1)}" dy="${index === 0 ? 0 : lineHeight}">${escapeXml(line)}</tspan>`)
            .join("");
          parts.push(`<text x="${centerX.toFixed(1)}" y="${startY.toFixed(1)}" fill="${escapeXml(stroke.color)}" font-size="${fontSize}" font-family="${escapeXml(ff)}" text-anchor="middle">${tspans}</text>`);
        }
      }
    }
    return `<g opacity="${stroke.opacity}">${parts.join("")}</g>`;
  }
  if (stroke.tool === "curve") {
    const path = catmullRomPath(stroke.points);
    if (!path) return "";
    const dasharray = strokeDasharray(stroke);
    const dasharrayAttr = dasharray ? ` stroke-dasharray="${dasharray}"` : "";
    return `<path d="${escapeXml(path)}" fill="none" stroke="${escapeXml(stroke.color)}" stroke-width="${stroke.width}" stroke-opacity="${stroke.opacity}" stroke-linecap="round" stroke-linejoin="round"${dasharrayAttr}/>`;
  }
  if (stroke.tool === "image") {
    const box = stroke.box;
    if (!box || !stroke.src) return "";
    const x = box.x.toFixed(1);
    const y = box.y.toFixed(1);
    const w = box.width.toFixed(1);
    const h = box.height.toFixed(1);
    const imgEl = `<image href="${escapeXml(stroke.src)}" x="${x}" y="${y}" width="${w}" height="${h}" opacity="${stroke.opacity}" preserveAspectRatio="none"/>`;
    if (!stroke.rotation) return imgEl;
    const cx = (box.x + box.width / 2).toFixed(1);
    const cy = (box.y + box.height / 2).toFixed(1);
    return `<g transform="rotate(${stroke.rotation}, ${cx}, ${cy})">${imgEl}</g>`;
  }
  const path = freehandStrokePath(stroke);
  if (!path) return "";
  return `<path d="${escapeXml(path)}" fill="${escapeXml(stroke.color)}" fill-opacity="${stroke.opacity}"/>`;
}

export function annotationToSvg(
  document: AnnotationDocument,
  opts: StrokeSvgOptions = {},
): string {
  const width = Math.max(1, Math.round(document.canvas.base_width));
  const height = Math.max(1, Math.round(document.canvas.content_height));
  const paths = document.strokes
    .map((stroke) => strokeToSvg(stroke, opts))
    .join("");
  return [
    `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}">`,
    `<metadata>${escapeXml(JSON.stringify({
      version: document.version,
      note_id: document.note_id,
      annotation_id: document.annotation_id,
      content_hash: document.content_hash,
    }))}</metadata>`,
    paths,
    "</svg>",
  ].join("");
}

/** 供 PNG 导出：在页面 canvas 上按真实系统/内置字体绘制文字层。 */
export function paintAnnotationTextLayer(
  ctx: CanvasRenderingContext2D,
  document: AnnotationDocument,
): void {
  for (const stroke of document.strokes) {
    const [start] = stroke.points;
    if (!start) continue;
    if (stroke.tool === "plaintext") {
      const text = stroke.text?.trim() || "";
      if (!text) continue;
      const box = stroke.box ?? { x: start.x, y: start.y, width: 160, height: 44 };
      const fontSize = stroke.fontSize ?? 20;
      const family = primaryFontFamily(stroke.fontFamily, text);
      const { lines, startY, centerX, lineHeight } = centeredTextLines(text, box, fontSize);
      paintCenteredLines(ctx, lines, centerX, startY, lineHeight, {
        fontSize,
        family,
        color: stroke.color,
        opacity: stroke.opacity,
        bold: stroke.fontWeight === "bold",
      });
    } else if (stroke.tool === "text") {
      const text = stroke.text?.trim() || "文字贴纸";
      const box = stroke.box ?? { x: start.x, y: start.y, width: 190, height: 104 };
      const fontSize = stroke.fontSize ?? 14;
      const family = primaryFontFamily(stroke.fontFamily, text);
      const { lines, startY, centerX, lineHeight } = centeredTextLines(text, box, fontSize, 12);
      paintCenteredLines(ctx, lines, centerX, startY, lineHeight, {
        fontSize,
        family,
        color: stroke.color || "#2d2a1f",
        opacity: stroke.opacity,
        bold: stroke.fontWeight === "bold",
      });
    } else if (stroke.tool === "table") {
      const box = stroke.box ?? { x: start.x, y: start.y, width: 320, height: 180 };
      const rows = stroke.tableRows ?? 3;
      const cols = stroke.tableCols ?? 3;
      const data = stroke.tableData ?? [];
      const fontSize = stroke.fontSize ?? 14;
      const family = primaryFontFamily(stroke.fontFamily, JSON.stringify(data));
      const colW = box.width / cols;
      const rowH = box.height / rows;
      for (let r = 0; r < rows; r++) {
        for (let c = 0; c < cols; c++) {
          const cell = String(data[r]?.[c] ?? "").trim();
          if (!cell) continue;
          const cellBox = { x: box.x + c * colW, y: box.y + r * rowH, width: colW, height: rowH };
          const { lines, startY, centerX, lineHeight } = centeredTextLines(cell, cellBox, fontSize, 4);
          paintCenteredLines(ctx, lines, centerX, startY, lineHeight, {
            fontSize,
            family,
            color: stroke.color,
            opacity: stroke.opacity,
            bold: stroke.fontWeight === "bold",
          });
        }
      }
    }
  }
}

function paintCenteredLines(
  ctx: CanvasRenderingContext2D,
  lines: string[],
  centerX: number,
  startY: number,
  lineHeight: number,
  style: { fontSize: number; family: string; color: string; opacity: number; bold?: boolean },
) {
  ctx.save();
  ctx.globalAlpha = style.opacity;
  ctx.fillStyle = style.color;
  ctx.textAlign = "center";
  ctx.textBaseline = "alphabetic";
  const weight = style.bold ? "bold " : "";
  // 页面上下文可直接用系统字体（如 Wawati SC）；内置字体靠 App.css @font-face
  ctx.font = `${weight}${style.fontSize}px "${style.family}", "Ma Shan Zheng", "Caveat", sans-serif`;
  lines.forEach((line, index) => {
    ctx.fillText(line, centerX, startY + index * lineHeight);
  });
  ctx.restore();
}

export async function inlineSvgImages(
  svg: string,
  resolveUrl: (src: string) => Promise<string | null>,
): Promise<string> {
  const re = /(<image\b[^>]*\shref=")([^"]+)(")/g;
  const srcs = new Set<string>();
  for (const m of svg.matchAll(re)) {
    if (!m[2].startsWith("data:")) srcs.add(m[2]);
  }
  if (srcs.size === 0) return svg;
  const resolved = new Map<string, string>();
  for (const src of srcs) {
    const dataUrl = await resolveUrl(src);
    if (dataUrl) resolved.set(src, dataUrl);
  }
  return svg.replace(re, (full, before, href, after) => {
    if (href.startsWith("data:")) return full;
    const dataUrl = resolved.get(href);
    return dataUrl ? `${before}${dataUrl}${after}` : full;
  });
}

function escapeXml(value: string): string {
  return value
    .replace(/&/g, "&amp;")
    .replace(/"/g, "&quot;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function wrapText(value: string, maxChars: number): string[] {
  return value
    .split(/\r?\n/)
    .flatMap((line) => {
      if (line.length <= maxChars) return [line];
      const chunks: string[] = [];
      for (let index = 0; index < line.length; index += maxChars) {
        chunks.push(line.slice(index, index + maxChars));
      }
      return chunks;
    });
}
