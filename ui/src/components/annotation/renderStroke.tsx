import {
  type FreehandOptions,
  catmullRomPath,
  freehandStrokePath,
  strokeDasharray,
  wavyLinePath,
} from "../../lib/annotations";
import { handwritingFontFamily } from "../../lib/handwritingFonts";
import type { AnnotationStroke } from "../../types";

export function renderStroke(stroke: AnnotationStroke, freehandOpts?: FreehandOptions) {
  const [start, end = start] = stroke.points;
  if (!start) return null;
  const dasharray = strokeDasharray(stroke);
  if (stroke.tool === "line") {
    if (stroke.lineStyle === "wavy") {
      return (
        <path
          key={stroke.id}
          d={wavyLinePath(stroke)}
          fill="none"
          stroke={stroke.color}
          strokeWidth={stroke.width}
          strokeOpacity={stroke.opacity}
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      );
    }
    return (
      <line
        key={stroke.id}
        x1={start.x}
        y1={start.y}
        x2={end.x}
        y2={end.y}
        stroke={stroke.color}
        strokeWidth={stroke.width}
        strokeOpacity={stroke.opacity}
        strokeLinecap="round"
        strokeDasharray={dasharray}
      />
    );
  }
  if (stroke.tool === "arrow") {
    const dx = end.x - start.x;
    const dy = end.y - start.y;
    const len = Math.hypot(dx, dy);
    if (len < 1) return null;
    const angle = Math.atan2(dy, dx);
    const headLen = Math.max(12, stroke.width * 5);
    const headAngle = Math.PI / 6;
    const lx = end.x - headLen * Math.cos(angle - headAngle);
    const ly = end.y - headLen * Math.sin(angle - headAngle);
    const rx = end.x - headLen * Math.cos(angle + headAngle);
    const ry = end.y - headLen * Math.sin(angle + headAngle);
    const arrowHead = (
      <path
        d={`M ${end.x} ${end.y} L ${lx} ${ly} L ${rx} ${ry} Z`}
        fill={stroke.color}
        stroke={stroke.color}
        strokeWidth={stroke.width * 0.5}
        strokeLinejoin="round"
      />
    );
    if (stroke.lineStyle === "wavy") {
      return (
        <g key={stroke.id} opacity={stroke.opacity}>
          <path
            d={wavyLinePath(stroke)}
            fill="none"
            stroke={stroke.color}
            strokeWidth={stroke.width}
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          {arrowHead}
        </g>
      );
    }
    const lineEndX = end.x - (headLen - stroke.width * 0.5) * (dx / len);
    const lineEndY = end.y - (headLen - stroke.width * 0.5) * (dy / len);
    return (
      <g key={stroke.id} opacity={stroke.opacity}>
        <line
          x1={start.x}
          y1={start.y}
          x2={lineEndX}
          y2={lineEndY}
          stroke={stroke.color}
          strokeWidth={stroke.width}
          strokeLinecap="round"
          strokeDasharray={dasharray}
        />
        {arrowHead}
      </g>
    );
  }
  if (stroke.tool === "rectangle") {
    const x = Math.min(start.x, end.x);
    const y = Math.min(start.y, end.y);
    const w = Math.abs(end.x - start.x);
    const h = Math.abs(end.y - start.y);
    
    // 背景样式与填充色
    let fillVal = "none";
    let patternEl = null;
    
    const legacyFill = (stroke as AnnotationStroke & { fill?: string }).fill;
    if (stroke.backgroundStyle === "solid" || (!stroke.backgroundStyle && legacyFill)) {
      fillVal = stroke.backgroundColor || legacyFill || "#ffe77a";
    } else if (stroke.backgroundStyle === "grid") {
      fillVal = `url(#grid-${stroke.id})`;
      patternEl = (
        <pattern id={`grid-${stroke.id}`} width="8" height="8" patternUnits="userSpaceOnUse">
          <path d="M 8 0 L 0 0 0 8" fill="none" stroke={stroke.backgroundColor || "#ffe77a"} strokeWidth="0.5" />
        </pattern>
      );
    } else if (stroke.backgroundStyle === "slash") {
      fillVal = `url(#slash-${stroke.id})`;
      patternEl = (
        <pattern id={`slash-${stroke.id}`} width="10" height="10" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
          <line x1="0" y1="0" x2="0" y2="10" stroke={stroke.backgroundColor || "#ffe77a"} strokeWidth="1.5" />
        </pattern>
      );
    }

    // 边框样式与颜色兜底保护
    const isNoneBorder = stroke.borderStyle === "none";
    const isNoneBg = stroke.backgroundStyle === "none" || !stroke.backgroundStyle;
    const finalBorderStyle = (isNoneBorder && isNoneBg) ? "solid" : (stroke.borderStyle || stroke.lineStyle || "solid");

    const strokeVal = finalBorderStyle === "none" ? "none" : (stroke.borderColor || stroke.color);
    const strokeWidthVal = finalBorderStyle === "none" ? 0 : (stroke.borderWidth !== undefined ? stroke.borderWidth : (stroke.width || 2));
    let strokeDash = undefined;
    if (finalBorderStyle === "dashed") {
      strokeDash = "5,5";
    } else if (finalBorderStyle === "dotted") {
      strokeDash = "2,2";
    }

    const rectEl = (
      <rect
        x={x}
        y={y}
        width={w}
        height={h}
        fill={fillVal}
        stroke={strokeVal}
        strokeWidth={strokeWidthVal}
        strokeOpacity={stroke.opacity}
        strokeDasharray={strokeDash}
        rx={8}
        ry={8}
      />
    );

    if (patternEl) {
      return (
        <g key={stroke.id}>
          <defs>{patternEl}</defs>
          {rectEl}
        </g>
      );
    }
    return <g key={stroke.id}>{rectEl}</g>;
  }
  if (stroke.tool === "ellipse") {
    const cx = (start.x + end.x) / 2;
    const cy = (start.y + end.y) / 2;
    const rx = Math.abs(end.x - start.x) / 2;
    const ry = Math.abs(end.y - start.y) / 2;

    // 背景样式与填充色
    let fillVal = "none";
    let patternEl = null;
    
    const legacyFill = (stroke as AnnotationStroke & { fill?: string }).fill;
    if (stroke.backgroundStyle === "solid" || (!stroke.backgroundStyle && legacyFill)) {
      fillVal = stroke.backgroundColor || legacyFill || "#ffe77a";
    } else if (stroke.backgroundStyle === "grid") {
      fillVal = `url(#grid-${stroke.id})`;
      patternEl = (
        <pattern id={`grid-${stroke.id}`} width="8" height="8" patternUnits="userSpaceOnUse">
          <path d="M 8 0 L 0 0 0 8" fill="none" stroke={stroke.backgroundColor || "#ffe77a"} strokeWidth="0.5" />
        </pattern>
      );
    } else if (stroke.backgroundStyle === "slash") {
      fillVal = `url(#slash-${stroke.id})`;
      patternEl = (
        <pattern id={`slash-${stroke.id}`} width="10" height="10" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
          <line x1="0" y1="0" x2="0" y2="10" stroke={stroke.backgroundColor || "#ffe77a"} strokeWidth="1.5" />
        </pattern>
      );
    }

    // 边框样式与颜色兜底保护
    const isNoneBorder = stroke.borderStyle === "none";
    const isNoneBg = stroke.backgroundStyle === "none" || !stroke.backgroundStyle;
    const finalBorderStyle = (isNoneBorder && isNoneBg) ? "solid" : (stroke.borderStyle || stroke.lineStyle || "solid");

    const strokeVal = finalBorderStyle === "none" ? "none" : (stroke.borderColor || stroke.color);
    const strokeWidthVal = finalBorderStyle === "none" ? 0 : (stroke.borderWidth !== undefined ? stroke.borderWidth : (stroke.width || 2));
    let strokeDash = undefined;
    if (finalBorderStyle === "dashed") {
      strokeDash = "5,5";
    } else if (finalBorderStyle === "dotted") {
      strokeDash = "2,2";
    }

    const ellipseEl = (
      <ellipse
        cx={cx}
        cy={cy}
        rx={rx}
        ry={ry}
        fill={fillVal}
        stroke={strokeVal}
        strokeWidth={strokeWidthVal}
        strokeOpacity={stroke.opacity}
        strokeDasharray={strokeDash}
      />
    );

    if (patternEl) {
      return (
        <g key={stroke.id}>
          <defs>{patternEl}</defs>
          {ellipseEl}
        </g>
      );
    }
    return <g key={stroke.id}>{ellipseEl}</g>;
  }
  if (stroke.tool === "curve") {
    const d = catmullRomPath(stroke.points);
    if (!d) return null;
    return (
      <path
        key={stroke.id}
        d={d}
        fill="none"
        stroke={stroke.color}
        strokeWidth={stroke.width}
        strokeOpacity={stroke.opacity}
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeDasharray={dasharray}
      />
    );
  }
  if (stroke.tool === "text" || stroke.tool === "plaintext") {
    return (
      <text
        key={stroke.id}
        x={start.x}
        y={start.y}
        fill={stroke.color}
        fillOpacity={stroke.opacity}
        fontSize={stroke.tool === "plaintext" ? 20 : Math.max(12, stroke.width * 5)}
        fontFamily={handwritingFontFamily(stroke.fontFamily, stroke.text)}
      >
        {stroke.text}
      </text>
    );
  }
  return (
    <path
      key={stroke.id}
      d={freehandStrokePath(stroke, freehandOpts)}
      fill={stroke.color}
      fillOpacity={stroke.opacity}
    />
  );
}
