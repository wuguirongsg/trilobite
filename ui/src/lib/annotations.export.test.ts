import { describe, expect, it } from "vitest";
import { annotationToSvg } from "../lib/annotations";
import type { AnnotationDocument } from "../types";

describe("annotationToSvg handwriting export layout", () => {
  const doc: AnnotationDocument = {
    version: 1,
    note_id: "t",
    annotation_id: "a",
    content_hash: "h",
    canvas: { coordinate_space: "editor-content", base_width: 794, content_height: 400 },
    strokes: [
      {
        id: "r1",
        tool: "rectangle",
        color: "#ede9fe",
        width: 0,
        opacity: 0.85,
        backgroundStyle: "solid",
        backgroundColor: "#ede9fe",
        borderStyle: "none",
        points: [
          { x: 60, y: 100, t: 0 },
          { x: 700, y: 140, t: 1 },
        ],
      },
      {
        id: "p1",
        tool: "plaintext",
        color: "#7c3aed",
        width: 1,
        opacity: 1,
        fontSize: 22,
        fontFamily: "Ma Shan Zheng",
        points: [{ x: 74, y: 108, t: 0 }],
        box: { x: 74, y: 108, width: 620, height: 26 },
        text: "日照篇",
      },
      {
        id: "s1",
        tool: "text",
        color: "#2d2a1f",
        width: 1,
        opacity: 0.95,
        fontSize: 16,
        fontFamily: "Ma Shan Zheng",
        points: [{ x: 200, y: 200, t: 0 }],
        box: { x: 200, y: 200, width: 190, height: 100 },
        text: "健康成长",
      },
    ],
  };

  it("centers text, keeps fontSize, and fills styled rectangles", () => {
    const svg = annotationToSvg(doc);
    expect(svg).toContain('text-anchor="middle"');
    expect(svg).toContain('font-size="22"');
    expect(svg).toContain('font-size="16"');
    expect(svg).toContain("Ma Shan Zheng");
    expect(svg).toContain('fill="#ede9fe"');
    expect(svg).toContain("rx=\"8\"");
  });
});
