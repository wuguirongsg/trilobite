import { useEffect, useRef, useState } from "react";

/**
 * 流式文本的平滑揭示。
 *
 * 背景：模型返回的 chunk 大小和到达节奏都不稳定，直接渲染时文字是「一次跳出一大段」；
 * 而正文是经 dangerouslySetInnerHTML 输出的，任何 CSS 淡入都会在每次内容更新时
 * 整体重播，反而更闪。所以把平滑做在「揭示长度」这一层：把一次性到达的文本摊平到
 * 固定帧率上逐帧吐出。
 *
 * 三条硬约束：
 * 1. 流结束必须一次给全 —— 否则会永久残留被截断的文本（比不平滑严重得多）。
 * 2. 落后太多就整段跳过 —— 快速输出时不能让画面越拖越远。
 * 3. 尊重 prefers-reduced-motion —— 与 .tlb-collapse / .tlb-block-in 的降级策略一致。
 */

/**
 * 揭示帧间隔：约 20fps。
 *
 * 每揭示一次都要把「最后一段」的 markdown 全量重新解析（marked + 代码高亮）并重建
 * 该段 DOM，所以帧间隔直接决定流式期间的 CPU 占用。32ms 在长回答上会吃满一帧预算
 * 导致掉帧，48ms 已经足够连贯。
 */
const FRAME_INTERVAL_MS = 48;

/** 每帧追赶剩余量的比例：既不会一口气吐完，也不会落后到肉眼可见的延迟。 */
const CATCH_UP_RATIO = 0.5;

/** 落后超过这么多字符就整段跳到最新，避免字幕式延迟累积。 */
const MAX_BACKLOG_CHARS = 600;

/**
 * 单帧最小揭示量。
 *
 * 没有下限时，backlog 只有 1~3 个字符也会触发一次「整段重解析 + 整段 DOM 重建」，
 * 是最不划算的情形（成本一样，观感没变化）。合并掉这类微小增量。
 */
const MIN_STEP_CHARS = 8;

/** 超过这个长度的回答不做逐字揭示：重解析成本远大于观感收益。 */
const MAX_SMOOTH_CHARS = 12000;

/**
 * 按文本长度拉长帧间隔。
 *
 * 揭示成本与已渲染文本长度近似线性（整段重解析 + 整段 DOM 重建），固定帧率在长回答
 * 上必然掉帧。拉长间隔比直接关掉划算：观感退化成「更粗的分段」，而不是一次性跳出
 * 一大段。
 */
function frameIntervalFor(length: number): number {
  if (length > 6000) return 96;
  if (length > 2500) return 64;
  return FRAME_INTERVAL_MS;
}

let reducedMotion: boolean | null = null;

function prefersReducedMotion(): boolean {
  if (reducedMotion === null) {
    reducedMotion =
      typeof window !== "undefined" &&
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  }
  return reducedMotion;
}

/** 截断点不要落在代理对中间，否则会渲染出半个 emoji。 */
function safeSlice(text: string, length: number): string {
  if (length >= text.length) return text;
  const code = text.charCodeAt(length - 1);
  return code >= 0xd800 && code <= 0xdbff ? text.slice(0, length - 1) : text.slice(0, length);
}

/**
 * @param text     完整文本（已到达的全部内容）
 * @param streaming 是否仍在流式接收；false 时立即返回全文
 */
export function useSmoothText(text: string, streaming?: boolean): string {
  const smooth = Boolean(streaming) && text.length <= MAX_SMOOTH_CHARS && !prefersReducedMotion();

  const [shown, setShown] = useState(text.length);
  const shownRef = useRef(text.length);
  const targetRef = useRef(text.length);
  const lastTickRef = useRef(0);

  useEffect(() => {
    targetRef.current = text.length;
    if (!smooth) {
      // 历史消息、流刚结束：必须一次给全，避免残留截断文本。
      shownRef.current = text.length;
      setShown(text.length);
    }
  }, [text.length, smooth]);

  useEffect(() => {
    if (!smooth) return;
    let frame = 0;
    const tick = (now: number) => {
      if (now - lastTickRef.current >= frameIntervalFor(targetRef.current)) {
        lastTickRef.current = now;
        const target = targetRef.current;
        const current = shownRef.current;
        if (current !== target) {
          const backlog = target - current;
          // backlog 为负说明文本被整体替换（重连重放 / 切换会话）：直接跟到目标长度。
          const next =
            backlog <= 0 || backlog > MAX_BACKLOG_CHARS
              ? target
              : current + Math.max(MIN_STEP_CHARS, Math.ceil(backlog * CATCH_UP_RATIO));
          const clamped = Math.max(0, Math.min(target, next));
          shownRef.current = clamped;
          setShown(clamped);
        }
      }
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [smooth]);

  return smooth ? safeSlice(text, shown) : text;
}
