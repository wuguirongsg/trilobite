import { describe, expect, it } from "vitest";
import {
  COMPANION_FLOAT_KEY,
  DEFAULT_FLOAT_STATE,
  FLOAT_EDGE,
  FLOAT_MAX_HEIGHT,
  FLOAT_MAX_WIDTH,
  FLOAT_MIN_HEIGHT,
  FLOAT_MIN_WIDTH,
  clampFloatState,
  moveFloat,
  parseFloatState,
  resizeFloat,
  saveFloatState,
} from "./companionFloat";

const VIEWPORT = { width: 1600, height: 1000 };

describe("companionFloat", () => {
  it("falls back to the default geometry when storage is empty or broken", () => {
    expect(parseFloatState(null)).toEqual(DEFAULT_FLOAT_STATE);
    expect(parseFloatState("{not json")).toEqual(DEFAULT_FLOAT_STATE);
    expect(parseFloatState(JSON.stringify({ width: "380", height: 200 }))).toEqual({
      ...DEFAULT_FLOAT_STATE,
      // 字符串宽度不认，回落到默认；200 低于下限，由 clamp 阶段处理，解析只认类型。
      height: 200,
    });
  });

  it("keeps the stored geometry when it is well formed", () => {
    const stored = { right: 40, bottom: 60, width: 500, height: 620, thumbnail: false };
    expect(parseFloatState(JSON.stringify(stored))).toEqual(stored);
  });

  it("clamps size and offset so the panel stays inside the workspace", () => {
    const tooBig = clampFloatState({ ...DEFAULT_FLOAT_STATE, width: 5000, height: 5000 }, VIEWPORT.width, VIEWPORT.height);
    expect(tooBig.width).toBe(FLOAT_MAX_WIDTH);
    expect(tooBig.height).toBe(FLOAT_MAX_HEIGHT);
    expect(tooBig.right).toBeGreaterThanOrEqual(FLOAT_EDGE);
    expect(tooBig.bottom).toBeGreaterThanOrEqual(FLOAT_EDGE);

    const tooSmall = clampFloatState({ ...DEFAULT_FLOAT_STATE, width: 10, height: 10 }, VIEWPORT.width, VIEWPORT.height);
    expect(tooSmall.width).toBe(FLOAT_MIN_WIDTH);
    expect(tooSmall.height).toBe(FLOAT_MIN_HEIGHT);
  });

  it("applies the minimum size even when the workspace is narrower than the panel", () => {
    // 窗口被拉到很窄：下限优先，宁可超出工作区也不要把面板压成一条缝。
    const state = clampFloatState(DEFAULT_FLOAT_STATE, 220, 180);
    expect(state.width).toBe(FLOAT_MIN_WIDTH);
    expect(state.height).toBe(FLOAT_MIN_HEIGHT);
    expect(state.right).toBe(FLOAT_EDGE);
    expect(state.bottom).toBe(FLOAT_EDGE);
  });

  it("moves with the pointer and stops at the edges instead of walking out", () => {
    const moved = moveFloat(DEFAULT_FLOAT_STATE, -200, -120, VIEWPORT.width, VIEWPORT.height);
    expect(moved.right).toBe(DEFAULT_FLOAT_STATE.right + 200);
    expect(moved.bottom).toBe(DEFAULT_FLOAT_STATE.bottom + 120);

    const pushedOut = moveFloat(DEFAULT_FLOAT_STATE, 5000, 5000, VIEWPORT.width, VIEWPORT.height);
    expect(pushedOut.right).toBe(FLOAT_EDGE);
    expect(pushedOut.bottom).toBe(FLOAT_EDGE);
  });

  it("keeps the left edge still while resizing from the bottom-right grip", () => {
    // 从离边缘足够远的位置开始：右侧没有余量时，尺寸变大就该被钳住而不是把面板推出可视区。
    const start = { ...DEFAULT_FLOAT_STATE, right: 200, bottom: 300 };
    const grown = resizeFloat(start, 80, 60, VIEWPORT.width, VIEWPORT.height);
    expect(grown.width).toBe(start.width + 80);
    expect(grown.height).toBe(start.height + 60);
    // 左/上边缘不动 = 右/下距离各减少同样的量。
    expect(grown.right).toBe(start.right - 80);
    expect(grown.bottom).toBe(start.bottom - 60);

    const shrunk = resizeFloat(start, -500, -500, VIEWPORT.width, VIEWPORT.height);
    expect(shrunk.width).toBe(FLOAT_MIN_WIDTH);
    expect(shrunk.height).toBe(FLOAT_MIN_HEIGHT);
  });

  it("saves the geometry and ignores a broken or missing storage", () => {
    const store = new Map<string, string>();
    const original = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
    Object.defineProperty(globalThis, "localStorage", {
      configurable: true,
      value: {
        getItem: (key: string) => store.get(key) ?? null,
        setItem: (key: string, value: string) => { store.set(key, value); },
      },
    });
    try {
      const target = { ...DEFAULT_FLOAT_STATE, right: 64, bottom: 220, thumbnail: false };
      saveFloatState(target);
      expect(store.get(COMPANION_FLOAT_KEY)).toBe(JSON.stringify(target));
      expect(parseFloatState(store.get(COMPANION_FLOAT_KEY) ?? null)).toEqual(target);

      // 写入失败（配额满/隐私模式）不该把拖拽弄崩。
      Object.defineProperty(globalThis, "localStorage", {
        configurable: true,
        value: { getItem: () => null, setItem: () => { throw new Error("quota"); } },
      });
      expect(() => saveFloatState(target)).not.toThrow();
    } finally {
      if (original) Object.defineProperty(globalThis, "localStorage", original);
      else delete (globalThis as { localStorage?: unknown }).localStorage;
    }
  });

  it("never resizes past the workspace even when dragged far", () => {
    const huge = resizeFloat(DEFAULT_FLOAT_STATE, 4000, 4000, VIEWPORT.width, VIEWPORT.height);
    expect(huge.right).toBeGreaterThanOrEqual(FLOAT_EDGE);
    expect(huge.width + huge.right).toBeLessThanOrEqual(VIEWPORT.width);
    expect(huge.height + huge.bottom).toBeLessThanOrEqual(VIEWPORT.height);
  });
});
