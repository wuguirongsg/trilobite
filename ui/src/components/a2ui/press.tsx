/** A2UI 按压反馈（M3 涟漪 / ripple）。
 *
 * 为什么要有：R3 只给了 hover 与 active 的**状态层**（叠色），按下时没有 M3 的水波扩散，
 * 触屏或快速点击时「到底按到了没有」缺少即时反馈。本模块补的是这一层。
 *
 * 边界（这三条比实现本身重要）：
 * - **纯装饰**：不 `preventDefault`、不 `stopPropagation`、不挂任何提交回调。
 *   L2 的幂等键仍是 `surfaceId:componentId:revision:actionName`，涟漪不参与、也不会
 *   让同一次点击被提交两次。
 * - **受减少动效约束**：系统开启「减少动态效果」时不生成涟漪；此时状态层（叠色）仍是反馈，
 *   信息没有丢失，只是不再有扩散动画。
 * - **只在原生 button 上用**。Radix 的受控控件（ToggleGroup.Item / Checkbox.Root）不为了
 *   塞装饰而重构其受控结构与类型，改用 recipes.css 里的 CSS 版中心涟漪——避免为装饰新增旁路。
 */

import { useCallback, useEffect, useRef, useState } from "react";
import type { PointerEvent as ReactPointerEvent, ReactNode } from "react";

/** 与 recipes.css 的 `--a2ui-ripple-duration` 默认值一致：动画结束即移除节点。 */
export const RIPPLE_DURATION_MS = 500;

export interface RippleItem {
  key: number;
  x: number;
  y: number;
  size: number;
}

/** 减少动效判定。没有 window / matchMedia（jsdom 之外的环境）时按「不减少」处理。 */
export function prefersReducedMotion(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") return false;
  try {
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  } catch {
    return false;
  }
}

export interface PressRippleApi {
  ripples: RippleItem[];
  onPointerDown: (event: ReactPointerEvent<HTMLElement>) => void;
}

/** 在指针按下的位置生成一枚涟漪，动画时长后自动移除。 */
export function usePressRipple(): PressRippleApi {
  const [ripples, setRipples] = useState<RippleItem[]>([]);
  const timers = useRef<number[]>([]);
  const seq = useRef(0);

  // 组件卸载时清掉未到期的定时器，避免对已卸载组件 setState。
  useEffect(
    () => () => {
      timers.current.forEach((timer) => window.clearTimeout(timer));
      timers.current = [];
    },
    [],
  );

  const onPointerDown = useCallback((event: ReactPointerEvent<HTMLElement>) => {
    // 键盘激活走 click（没有坐标，也就没有涟漪的原点），这里只处理指针按压。
    if (event.pointerType === "mouse" && event.button !== 0) return;
    if (prefersReducedMotion()) return;
    const rect = event.currentTarget.getBoundingClientRect();
    const size = Math.max(rect.width, rect.height) * 2;
    const key = (seq.current += 1);
    setRipples((prev) => [
      ...prev,
      { key, x: event.clientX - rect.left, y: event.clientY - rect.top, size },
    ]);
    const timer = window.setTimeout(() => {
      setRipples((prev) => prev.filter((item) => item.key !== key));
      timers.current = timers.current.filter((item) => item !== timer);
    }, RIPPLE_DURATION_MS);
    timers.current.push(timer);
  }, []);

  return { ripples, onPointerDown };
}

/** 装饰层：`pointer-events: none` 写死在 CSS 里，确保它永远拦不到指针。 */
export function RippleLayer({ ripples }: { ripples: RippleItem[] }): ReactNode {
  if (ripples.length === 0) return null;
  return (
    <span className="a2ui-ripple-layer" aria-hidden>
      {ripples.map((item) => (
        <span
          key={item.key}
          className="a2ui-ripple"
          style={{
            left: `${item.x}px`,
            top: `${item.y}px`,
            width: `${item.size}px`,
            height: `${item.size}px`,
          }}
        />
      ))}
    </span>
  );
}
