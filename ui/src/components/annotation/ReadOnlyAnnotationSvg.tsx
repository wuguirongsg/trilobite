import { useMemo } from "react";
import { strokeBounds } from "../../lib/annotationGeometry";
import { handwritingFontFamily } from "../../lib/handwritingFonts";
import { useHandwritingStore } from "../../stores/handwritingStore";
import type { AnnotationDocument, AnnotationStroke } from "../../types";
import { renderStroke } from "./renderStroke";

interface ReadOnlyAnnotationSvgProps {
  document: AnnotationDocument;
  imageUrlCache: Map<string, string>;
  scale: number;
}

function getTextBoxStyle(stroke: AnnotationStroke) {
  const isPlain = stroke.tool === "plaintext";
  const bgStyle = stroke.backgroundStyle ?? (isPlain ? "none" : "solid");
  const bgColor = stroke.backgroundColor ?? (isPlain ? "transparent" : "#ffe77a");
  const bStyle = stroke.borderStyle ?? (isPlain ? "none" : "solid");
  const bColor = stroke.borderColor ?? (isPlain ? "transparent" : "#d8b23d");
  const bWidth = stroke.borderWidth ?? 1;

  const styleObj: React.CSSProperties = {
    borderRadius: "8px",
  };

  if (bStyle === "none") {
    styleObj.border = "none";
  } else {
    styleObj.border = `${bWidth}px ${bStyle} ${bColor}`;
  }

  if (bgStyle === "none") {
    styleObj.background = "transparent";
  } else if (bgStyle === "solid") {
    styleObj.background = bgColor;
  } else if (bgStyle === "grid") {
    styleObj.backgroundColor = bgColor;
    styleObj.backgroundImage = `linear-gradient(to right, ${bColor} 1px, transparent 1px), linear-gradient(to bottom, ${bColor} 1px, transparent 1px)`;
    styleObj.backgroundSize = "16px 16px";
  } else if (bgStyle === "slash") {
    styleObj.backgroundColor = bgColor;
    styleObj.backgroundImage = `repeating-linear-gradient(45deg, transparent, transparent 8px, ${bColor} 8px, ${bColor} 9px)`;
  }

  return styleObj;
}

function ReadOnlyTextSticker({ stroke }: { stroke: AnnotationStroke }) {
  const [start] = stroke.points;
  if (!start) return null;
  const box = stroke.box ?? { x: start.x, y: start.y, width: 190, height: 104 };
  return (
    <foreignObject
      key={stroke.id}
      x={box.x}
      y={box.y}
      width={box.width}
      height={box.height}
      opacity={stroke.opacity}
    >
      <div
        className="annotation-sticky-note"
        style={{
          ...getTextBoxStyle(stroke),
          ...(stroke.fontSize !== undefined ? { fontSize: `${stroke.fontSize}px` } : {}),
          ...(stroke.fontWeight ? { fontWeight: stroke.fontWeight } : {}),
          fontFamily: handwritingFontFamily(stroke.fontFamily, stroke.text),
        }}
      >
        <div className={`annotation-sticky-note-text ${stroke.text?.trim() ? "" : "is-empty"}`}>
          {stroke.text?.trim() || ""}
        </div>
      </div>
    </foreignObject>
  );
}

function ReadOnlyPlainText({ stroke }: { stroke: AnnotationStroke }) {
  const [start] = stroke.points;
  if (!start) return null;
  const box = stroke.box ?? { x: start.x, y: start.y, width: 160, height: 44 };
  return (
    <foreignObject key={stroke.id} x={box.x} y={box.y} width={box.width} height={box.height}>
      <div
        className="annotation-plaintext"
        style={{
          color: stroke.color,
          ...getTextBoxStyle(stroke),
          ...(stroke.fontSize !== undefined ? { fontSize: `${stroke.fontSize}px` } : {}),
          ...(stroke.fontWeight ? { fontWeight: stroke.fontWeight } : {}),
          fontFamily: handwritingFontFamily(stroke.fontFamily, stroke.text),
        }}
      >
        <div className={`annotation-plaintext-text ${stroke.text?.trim() ? "" : "is-empty"}`}>
          {stroke.text?.trim() || ""}
        </div>
      </div>
    </foreignObject>
  );
}

function ReadOnlyTable({ stroke }: { stroke: AnnotationStroke }) {
  const [start] = stroke.points;
  if (!start) return null;
  const box = stroke.box ?? { x: start.x, y: start.y, width: 320, height: 180 };
  const rows = stroke.tableRows ?? 3;
  const cols = stroke.tableCols ?? 3;
  const tableData = stroke.tableData ?? Array.from({ length: rows }, () => Array(cols).fill(""));
  const tableStyle = getTextBoxStyle(stroke);

  return (
    <foreignObject
      key={stroke.id}
      x={box.x}
      y={box.y}
      width={box.width}
      height={box.height}
      opacity={stroke.opacity}
    >
      <div
        className="annotation-table-container"
        style={{
          ...tableStyle,
          width: "100%",
          height: "100%",
          overflow: "auto",
          display: "flex",
          flexDirection: "column",
          boxSizing: "border-box",
          borderRadius: "4px",
        }}
      >
        <table
          className="annotation-table"
          style={{
            width: "100%",
            height: "100%",
            borderCollapse: "collapse",
            tableLayout: "fixed",
            fontFamily: handwritingFontFamily(stroke.fontFamily, JSON.stringify(stroke.tableData ?? "")),
            fontSize: stroke.fontSize ? `${stroke.fontSize}px` : "14px",
            fontWeight: stroke.fontWeight || "normal",
            color: stroke.color || "inherit",
          }}
        >
          <tbody>
            {Array.from({ length: rows }).map((_, r) => (
              <tr key={r}>
                {Array.from({ length: cols }).map((_, c) => {
                  const cellText = (tableData[r] && tableData[r][c]) || "";
                  return (
                    <td
                      key={c}
                      style={{
                        border: `1px solid ${stroke.borderColor || '#d8b23d'}`,
                        padding: "6px",
                        height: `${100 / rows}%`,
                        width: `${100 / cols}%`,
                      }}
                    >
                      <div
                        style={{
                          width: "100%",
                          height: "100%",
                          overflow: "hidden",
                          textOverflow: "ellipsis",
                          whiteSpace: "pre-wrap",
                          wordBreak: "break-all",
                        }}
                      >
                        {cellText}
                      </div>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </foreignObject>
  );
}

function ReadOnlyImage({
  stroke,
  imageUrlCache,
}: {
  stroke: AnnotationStroke;
  imageUrlCache: Map<string, string>;
}) {
  const box = strokeBounds(stroke);
  if (!box || !stroke.src) return null;
  const imgUrl = imageUrlCache.get(stroke.src);
  if (!imgUrl) return null;
  const el = (
    <image
      key={stroke.id}
      href={imgUrl}
      x={box.x}
      y={box.y}
      width={box.width}
      height={box.height}
      opacity={stroke.opacity}
      preserveAspectRatio="none"
    />
  );
  if (!stroke.rotation) return el;
  return (
    <g key={stroke.id} transform={`rotate(${stroke.rotation}, ${box.x + box.width / 2}, ${box.y + box.height / 2})`}>
      {el}
    </g>
  );
}

export default function ReadOnlyAnnotationSvg({
  document,
  imageUrlCache,
  scale,
}: ReadOnlyAnnotationSvgProps) {
  const thinning = useHandwritingStore((s) => s.config.thinning);
  const smoothing = useHandwritingStore((s) => s.config.smoothing);
  const streamline = useHandwritingStore((s) => s.config.streamline);
  const handwritingConfig = useMemo(
    () => ({ thinning, smoothing, streamline }),
    [thinning, smoothing, streamline],
  );

  const renderStrokeNode = (stroke: AnnotationStroke) => {
    if (stroke.tool === "text") return <ReadOnlyTextSticker key={stroke.id} stroke={stroke} />;
    if (stroke.tool === "plaintext") return <ReadOnlyPlainText key={stroke.id} stroke={stroke} />;
    if (stroke.tool === "table") return <ReadOnlyTable key={stroke.id} stroke={stroke} />;
    if (stroke.tool === "image") {
      return <ReadOnlyImage key={stroke.id} stroke={stroke} imageUrlCache={imageUrlCache} />;
    }
    const el = renderStroke(stroke, handwritingConfig);
    if (!el || !stroke.rotation) return el;
    const bounds = strokeBounds(stroke);
    if (!bounds) return el;
    const cx = bounds.x + bounds.width / 2;
    const cy = bounds.y + bounds.height / 2;
    return (
      <g key={stroke.id} transform={`rotate(${stroke.rotation}, ${cx}, ${cy})`}>
        {el}
      </g>
    );
  };

  return (
    <svg
      className="annotation-svg"
      width={Math.max(1, document.canvas.base_width * scale)}
      height={Math.max(1, document.canvas.content_height * scale)}
      viewBox={`0 0 ${document.canvas.base_width} ${document.canvas.content_height}`}
      style={{ pointerEvents: "none" }}
    >
      {document.strokes.map(renderStrokeNode)}
    </svg>
  );
}
