import { describe, it, expect } from "vitest";
import type { AnnotationStroke } from "../types";
import {
  shiftStroke,
  pointsToRect,
  expandedRect,
  strokeBounds,
  rectsIntersect,
  normalizeSelectionRect,
} from "./annotationGeometry";

function makeStroke(partial: Partial<AnnotationStroke>): AnnotationStroke {
  return {
    id: "s1",
    tool: "pen",
    color: "#000000",
    width: 4,
    opacity: 1,
    points: [{ x: 0, y: 0, t: 0 }],
    ...partial,
  };
}

describe("shiftStroke", () => {
  it("平移每个点并保留其它字段", () => {
    const stroke = makeStroke({ points: [{ x: 10, y: 20, t: 0, p: 0.5 }] });
    const result = shiftStroke(stroke, 5, 7);
    expect(result.points).toEqual([{ x: 15, y: 27, t: 0, p: 0.5 }]);
    expect(result.id).toBe("s1");
    expect(result).not.toBe(stroke);
  });

  it("有 box 时同步平移 box，无 box 时不引入 box", () => {
    const withBox = makeStroke({
      tool: "text",
      points: [{ x: 0, y: 0, t: 0 }],
      box: { x: 5, y: 5, width: 30, height: 40 },
    });
    expect(shiftStroke(withBox, 5, 7).box).toEqual({ x: 10, y: 12, width: 30, height: 40 });

    const noBox = makeStroke({ points: [{ x: 1, y: 2, t: 0 }] });
    expect(shiftStroke(noBox, 1, 1).box).toBeUndefined();
  });

  it("坐标保留一位小数", () => {
    const stroke = makeStroke({ points: [{ x: 1, y: 1, t: 0 }] });
    expect(shiftStroke(stroke, 0.04, 0.05).points[0]).toMatchObject({ x: 1, y: 1.1 });
  });
});

describe("pointsToRect", () => {
  it("取最小角与绝对宽高", () => {
    expect(pointsToRect({ x: 30, y: 40, t: 0 }, { x: 10, y: 100, t: 0 })).toEqual({
      x: 10,
      y: 40,
      width: 20,
      height: 60,
    });
  });
});

describe("expandedRect", () => {
  it("四向外扩 padding", () => {
    expect(expandedRect({ x: 10, y: 20, width: 30, height: 40 }, 5)).toEqual({
      x: 5,
      y: 15,
      width: 40,
      height: 50,
    });
  });
});

describe("strokeBounds", () => {
  it("无点返回 null", () => {
    expect(strokeBounds(makeStroke({ points: [] }))).toBeNull();
  });

  it("text 有 box 返回 box，无 box 用默认尺寸", () => {
    const box = { x: 1, y: 2, width: 50, height: 60 };
    expect(strokeBounds(makeStroke({ tool: "text", box, points: [{ x: 9, y: 9, t: 0 }] }))).toEqual(box);
    expect(strokeBounds(makeStroke({ tool: "text", points: [{ x: 7, y: 8, t: 0 }] }))).toEqual({
      x: 7,
      y: 8,
      width: 190,
      height: 104,
    });
  });

  it("plaintext 无 box 用默认尺寸", () => {
    expect(strokeBounds(makeStroke({ tool: "plaintext", points: [{ x: 7, y: 8, t: 0 }] }))).toEqual({
      x: 7,
      y: 8,
      width: 160,
      height: 44,
    });
  });

  it("line/arrow/rectangle/ellipse 用两端点矩形并按 max(6,width) 外扩", () => {
    const stroke = makeStroke({
      tool: "line",
      width: 4,
      points: [
        { x: 0, y: 0, t: 0 },
        { x: 10, y: 10, t: 0 },
      ],
    });
    expect(strokeBounds(stroke)).toEqual({ x: -6, y: -6, width: 22, height: 22 });
  });

  it("pen 包络全部点并按 max(8,width) 外扩", () => {
    const stroke = makeStroke({
      tool: "pen",
      width: 2,
      points: [
        { x: 0, y: 0, t: 0 },
        { x: 10, y: 4, t: 0 },
        { x: 4, y: 12, t: 0 },
      ],
    });
    expect(strokeBounds(stroke)).toEqual({ x: -8, y: -8, width: 26, height: 28 });
  });
});

describe("rectsIntersect", () => {
  const a = { x: 0, y: 0, width: 10, height: 10 };
  it("重叠返回 true", () => {
    expect(rectsIntersect(a, { x: 5, y: 5, width: 10, height: 10 })).toBe(true);
  });
  it("分离返回 false", () => {
    expect(rectsIntersect(a, { x: 20, y: 20, width: 5, height: 5 })).toBe(false);
  });
  it("边缘相接（闭区间）返回 true", () => {
    expect(rectsIntersect(a, { x: 10, y: 0, width: 5, height: 5 })).toBe(true);
  });
});

describe("normalizeSelectionRect", () => {
  it("宽或高 >=3 时原样返回", () => {
    const rect = { x: 0, y: 0, width: 5, height: 1 };
    expect(normalizeSelectionRect(rect)).toBe(rect);
  });
  it("过小的点选向外扩 8", () => {
    expect(normalizeSelectionRect({ x: 0, y: 0, width: 1, height: 1 })).toEqual({
      x: -8,
      y: -8,
      width: 17,
      height: 17,
    });
  });
});
