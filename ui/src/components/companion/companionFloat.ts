/**
 * A 执行台浮层的几何与缩略态（REQ-143）。
 *
 * 浮层不用 left/top 而用「距工作区右/下边缘的距离」记位置：窗口变宽变窄或
 * 侧栏折叠时它自然贴住右下角，不会先漂到可视区外再被钳回来。
 *
 * 缩略态是等比缩略：内容按 1/scale 的逻辑尺寸排版，再用 transform 缩回 scale，
 * 于是缩略图里装下的是一整块面板，而不是把面板裁掉一半。
 * 纯函数在这里，组件只负责把结果塞进内联样式，边界规则可以被单测覆盖。
 */
export const COMPANION_FLOAT_KEY = "tlb-companion-float";

/** 缩略态比例。0.55 下 400px 宽的浮层装得下 ~727px 逻辑宽的面板。 */
export const FLOAT_THUMBNAIL_SCALE = 0.55;

export const FLOAT_DEFAULT_WIDTH = 400;
export const FLOAT_DEFAULT_HEIGHT = 480;
export const FLOAT_MIN_WIDTH = 260;
export const FLOAT_MIN_HEIGHT = 220;
export const FLOAT_MAX_WIDTH = 760;
export const FLOAT_MAX_HEIGHT = 900;

/** 浮层与工作区边缘的最小空隙。 */
export const FLOAT_EDGE = 12;
/** 默认贴右下角时留的间距。 */
export const FLOAT_DEFAULT_OFFSET = 18;
/**
 * 默认再往上抬一截：对话输入区固定在底部，浮层压在上面会挡住发送按钮与模型设置。
 * 用户拖动过之后就以他记下的位置为准。
 */
export const FLOAT_DEFAULT_BOTTOM = 170;

export interface CompanionFloatState {
  /** 面板右边缘到工作区右边缘的距离。 */
  right: number;
  /** 面板下边缘到工作区下边缘的距离。 */
  bottom: number;
  width: number;
  height: number;
  /** true = 等比缩略图（不可交互，点一下放大），false = 原尺寸可交互。 */
  thumbnail: boolean;
}

export const DEFAULT_FLOAT_STATE: CompanionFloatState = {
  right: FLOAT_DEFAULT_OFFSET,
  bottom: FLOAT_DEFAULT_BOTTOM,
  width: FLOAT_DEFAULT_WIDTH,
  height: FLOAT_DEFAULT_HEIGHT,
  thumbnail: true,
};

function clamp(value: number, min: number, max: number): number {
  if (!Number.isFinite(value)) return min;
  return Math.round(Math.max(min, Math.min(max, value)));
}

/**
 * 可视区可能比面板最小尺寸还小（窗口被拉到很窄）。
 * 这时下限优先：宁可略微超出工作区，也不要把面板压成一条缝。
 */
function limits(containerWidth: number, containerHeight: number) {
  return {
    maxWidth: Math.max(FLOAT_MIN_WIDTH, Math.min(FLOAT_MAX_WIDTH, containerWidth - FLOAT_EDGE * 2)),
    maxHeight: Math.max(FLOAT_MIN_HEIGHT, Math.min(FLOAT_MAX_HEIGHT, containerHeight - FLOAT_EDGE * 2)),
  };
}

export function clampFloatSize(
  state: CompanionFloatState,
  containerWidth: number,
  containerHeight: number,
): { width: number; height: number } {
  const { maxWidth, maxHeight } = limits(containerWidth, containerHeight);
  return {
    width: clamp(state.width, FLOAT_MIN_WIDTH, maxWidth),
    height: clamp(state.height, FLOAT_MIN_HEIGHT, maxHeight),
  };
}

export function clampFloatOffset(
  state: CompanionFloatState,
  containerWidth: number,
  containerHeight: number,
): { right: number; bottom: number } {
  const maxRight = Math.max(FLOAT_EDGE, containerWidth - state.width - FLOAT_EDGE);
  const maxBottom = Math.max(FLOAT_EDGE, containerHeight - state.height - FLOAT_EDGE);
  return {
    right: clamp(state.right, FLOAT_EDGE, maxRight),
    bottom: clamp(state.bottom, FLOAT_EDGE, maxBottom),
  };
}

/** 先钳尺寸、再按钳后的尺寸钳位置：否则大面板会以旧尺寸算出越界的位置。 */
export function clampFloatState(
  state: CompanionFloatState,
  containerWidth: number,
  containerHeight: number,
): CompanionFloatState {
  const size = clampFloatSize(state, containerWidth, containerHeight);
  const offset = clampFloatOffset({ ...state, ...size }, containerWidth, containerHeight);
  return { ...state, ...size, ...offset };
}

/** 拖动标题栏：向右/下拖等于离右/下边缘更近，所以位移要取反。 */
export function moveFloat(
  state: CompanionFloatState,
  dx: number,
  dy: number,
  containerWidth: number,
  containerHeight: number,
): CompanionFloatState {
  return clampFloatState(
    { ...state, right: state.right - dx, bottom: state.bottom - dy },
    containerWidth,
    containerHeight,
  );
}

/**
 * 拖右下角改尺寸：左/上边缘保持不动，所以宽高增加多少，右/下距离就减少多少。
 * 尺寸先单独钳到上下限，再统一走 clampFloatState 收尾。
 */
export function resizeFloat(
  state: CompanionFloatState,
  dx: number,
  dy: number,
  containerWidth: number,
  containerHeight: number,
): CompanionFloatState {
  const { maxWidth, maxHeight } = limits(containerWidth, containerHeight);
  const width = clamp(state.width + dx, FLOAT_MIN_WIDTH, maxWidth);
  const height = clamp(state.height + dy, FLOAT_MIN_HEIGHT, maxHeight);
  return clampFloatState(
    {
      ...state,
      width,
      height,
      right: state.right - (width - state.width),
      bottom: state.bottom - (height - state.height),
    },
    containerWidth,
    containerHeight,
  );
}

/**
 * 解析持久化的浮层几何。字段缺失、类型不对、JSON 损坏都回落默认值——
 * 布局记忆不该让整块 A 执行台打不开。
 */
export function parseFloatState(raw: string | null): CompanionFloatState {
  if (!raw) return DEFAULT_FLOAT_STATE;
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object") return DEFAULT_FLOAT_STATE;
    const value = parsed as Partial<Record<keyof CompanionFloatState, unknown>>;
    const readNumber = (input: unknown, fallback: number) =>
      typeof input === "number" && Number.isFinite(input) ? input : fallback;
    return {
      right: readNumber(value.right, DEFAULT_FLOAT_STATE.right),
      bottom: readNumber(value.bottom, DEFAULT_FLOAT_STATE.bottom),
      width: readNumber(value.width, DEFAULT_FLOAT_STATE.width),
      height: readNumber(value.height, DEFAULT_FLOAT_STATE.height),
      thumbnail: typeof value.thumbnail === "boolean" ? value.thumbnail : DEFAULT_FLOAT_STATE.thumbnail,
    };
  } catch {
    return DEFAULT_FLOAT_STATE;
  }
}

export function saveFloatState(state: CompanionFloatState): void {
  try {
    localStorage.setItem(COMPANION_FLOAT_KEY, JSON.stringify(state));
  } catch {
    // 存储不可用（隐私模式/配额满）时布局照常工作，只是下次不再记住。
  }
}
