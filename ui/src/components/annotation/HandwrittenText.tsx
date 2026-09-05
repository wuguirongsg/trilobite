import { memo, useMemo } from "react";

interface HandwrittenTextProps {
  text: string;
  seed: string;
  fontSize?: number;
  /** 字体族，透传给渲染容器，使各字符 span 通过 CSS 继承获得正确字体。 */
  fontFamily?: string;
  /** 抖动强度倍率,0 = 完全工整,1 = 默认强度,可调更高更夸张。 */
  intensity?: number;
}

function hash01(input: string): number {
  let h = 2166136261;
  for (let i = 0; i < input.length; i += 1) {
    h ^= input.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return (h >>> 0) / 4294967295;
}

/**
 * 手写体逐字符渲染:字号、字间距、基线位置带确定性伪随机波动,
 * 模拟手写不规则感(不含倾斜)。同一 seed+文字内容每次渲染效果一致。
 */
function clampFinite(value: number | undefined, fallback: number, min: number, max: number): number {
  return Number.isFinite(value) ? Math.min(max, Math.max(min, value as number)) : fallback;
}

function HandwrittenTextInner({ text, seed, fontSize = 20, fontFamily, intensity = 1 }: HandwrittenTextProps) {
  const safeFontSize = clampFinite(fontSize, 20, 8, 96);
  const safeIntensity = clampFinite(intensity, 1, 0, 2);
  const nodes = useMemo(() => {
    let visibleIndex = 0;
    return Array.from(text).map((char, i) => {
      if (char === "\n" || char === " " || char === "\t") {
        return char;
      }
      const charSeed = `${seed}:${visibleIndex}`;
      visibleIndex += 1;
      const scale = 1 + (hash01(`${charSeed}:s`) - 0.5) * 0.26 * safeIntensity;
      const dy = (hash01(`${charSeed}:y`) - 0.5) * safeFontSize * 0.2 * safeIntensity;
      const spacing = (hash01(`${charSeed}:x`) - 0.5) * safeFontSize * 0.16 * safeIntensity;
      return (
        <span
          key={i}
          style={{
            position: "relative",
            top: `${dy.toFixed(1)}px`,
            fontSize: `${scale.toFixed(3)}em`,
            marginRight: `${spacing.toFixed(1)}px`,
          }}
        >
          {char}
        </span>
      );
    });
  }, [text, seed, safeFontSize, safeIntensity]);
  // 用包裹 span 应用字体，使内部各字符 span 通过 CSS 继承获得正确字体
  return fontFamily
    ? <span style={{ fontFamily }}>{nodes}</span>
    : <>{nodes}</>;
}

export const HandwrittenText = memo(HandwrittenTextInner);

