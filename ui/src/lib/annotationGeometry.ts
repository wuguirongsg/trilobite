import type { AnnotationPoint, AnnotationStroke } from "../types";

export interface Rect {
  x: number;
  y: number;
  width: number;
  height: number;
}

export function shiftStroke(stroke: AnnotationStroke, dx: number, dy: number): AnnotationStroke {
  return {
    ...stroke,
    points: stroke.points.map((p) => ({
      ...p,
      x: Number((p.x + dx).toFixed(1)),
      y: Number((p.y + dy).toFixed(1)),
    })),
    ...(stroke.box
      ? { box: { ...stroke.box, x: Number((stroke.box.x + dx).toFixed(1)), y: Number((stroke.box.y + dy).toFixed(1)) } }
      : {}),
  };
}

export function pointsToRect(start: AnnotationPoint, end: AnnotationPoint): Rect {
  const x = Math.min(start.x, end.x);
  const y = Math.min(start.y, end.y);
  return {
    x,
    y,
    width: Math.abs(end.x - start.x),
    height: Math.abs(end.y - start.y),
  };
}

export function expandedRect(rect: Rect, padding: number): Rect {
  return {
    x: rect.x - padding,
    y: rect.y - padding,
    width: rect.width + padding * 2,
    height: rect.height + padding * 2,
  };
}

export function strokeBounds(stroke: AnnotationStroke): Rect | null {
  const [start, end = start] = stroke.points;
  if (!start) return null;
  if (stroke.tool === "text") {
    return stroke.box ?? { x: start.x, y: start.y, width: 190, height: 104 };
  }
  if (stroke.tool === "plaintext") {
    return stroke.box ?? { x: start.x, y: start.y, width: 160, height: 44 };
  }
  if (stroke.tool === "image") {
    return stroke.box ?? { x: start.x, y: start.y, width: 240, height: 180 };
  }
  if (stroke.tool === "line" || stroke.tool === "arrow" || stroke.tool === "rectangle" || stroke.tool === "ellipse") {
    return expandedRect(pointsToRect(start, end), Math.max(6, stroke.width));
  }
  const xs = stroke.points.map((point) => point.x);
  const ys = stroke.points.map((point) => point.y);
  const rect = {
    x: Math.min(...xs),
    y: Math.min(...ys),
    width: Math.max(...xs) - Math.min(...xs),
    height: Math.max(...ys) - Math.min(...ys),
  };
  return expandedRect(rect, Math.max(8, stroke.width));
}

/** 将 stroke 的 points/box 坐标缩放到新包围盒（保留 rotation） */
export function scaleStroke(stroke: AnnotationStroke, fromRect: Rect, toRect: Rect): AnnotationStroke {
  const scaleX = toRect.width / Math.max(1, fromRect.width);
  const scaleY = toRect.height / Math.max(1, fromRect.height);
  const mapX = (x: number) => Number((toRect.x + (x - fromRect.x) * scaleX).toFixed(1));
  const mapY = (y: number) => Number((toRect.y + (y - fromRect.y) * scaleY).toFixed(1));
  return {
    ...stroke,
    points: stroke.points.map((p) => ({ ...p, x: mapX(p.x), y: mapY(p.y) })),
    ...(stroke.box
      ? {
          box: {
            x: mapX(stroke.box.x),
            y: mapY(stroke.box.y),
            width: Number((stroke.box.width * scaleX).toFixed(1)),
            height: Number((stroke.box.height * scaleY).toFixed(1)),
          },
        }
      : {}),
  };
}

export function rectsIntersect(a: Rect, b: Rect): boolean {
  return a.x <= b.x + b.width &&
    a.x + a.width >= b.x &&
    a.y <= b.y + b.height &&
    a.y + a.height >= b.y;
}

export function normalizeSelectionRect(rect: Rect): Rect {
  if (rect.width >= 3 || rect.height >= 3) return rect;
  return expandedRect(rect, 8);
}
