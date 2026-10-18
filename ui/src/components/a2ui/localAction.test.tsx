// @vitest-environment jsdom

/** L1 本地交互（REQ-106）：本地动作的纯函数语义与按钮行为。
 *
 * 核心不变量：本地按钮**不调 submit**——它只改本卡 dataModel，因此不组载荷、不发请求、
 * 不起 run、不花 token。这里的断言直接钉住"点击后 submit 未被调用"，而不是间接观察副作用。
 */

import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { A2uiButton } from "./components/primitives";
import { applyLocalOp } from "./surfaceModel";

// 环境补丁（与 A2uiSurface.test.tsx 同因）：A2uiButton 经 MarkdownContent → ChatMermaid
// 间接触达 themeStore，它在**导入期**就读 window.matchMedia 与 localStorage。vi.hoisted 会被
// 提升到 import 之前执行，因此补丁先于模块求值生效；缺了它整个用例文件在收集期就崩。
vi.hoisted(() => {
  const store = new Map<string, string>();
  (globalThis as { localStorage?: Storage }).localStorage ??= {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => {
      store.set(key, String(value));
    },
    removeItem: (key: string) => {
      store.delete(key);
    },
    clear: () => {
      store.clear();
    },
    key: (index: number) => Array.from(store.keys())[index] ?? null,
    get length() {
      return store.size;
    },
  } as Storage;
  if (typeof window !== "undefined" && typeof window.matchMedia !== "function") {
    Object.defineProperty(window, "matchMedia", {
      writable: true,
      value: (query: string) => ({
        matches: false,
        media: query,
        onchange: null,
        addEventListener: () => {},
        removeEventListener: () => {},
        addListener: () => {},
        removeListener: () => {},
        dispatchEvent: () => false,
      }),
    });
  }
});

// act(...) 警告只是环境标记没设，测的仍是真实点击路径；设上让输出保持干净。
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

describe("applyLocalOp", () => {
  it("set 顶层路径", () => {
    expect(applyLocalOp({ step: 1 }, "set", "/step", 2)).toEqual({ step: 2 });
  });

  it("不改原对象（返回新对象）", () => {
    const before = { step: 1 };
    const after = applyLocalOp(before, "set", "/step", 2);
    expect(before.step).toBe(1);
    expect(after).not.toBe(before);
  });

  it("set 嵌套路径并逐层复制", () => {
    const before = { form: { city: "上海" } };
    const after = applyLocalOp(before, "set", "/form/city", "北京");
    expect(after).toEqual({ form: { city: "北京" } });
    expect(before.form.city).toBe("上海");
  });

  it("中间层缺失时补空对象", () => {
    expect(applyLocalOp({}, "set", "/a/b", 1)).toEqual({ a: { b: 1 } });
  });

  it("中间层是标量时替换成对象而不是报错", () => {
    expect(applyLocalOp({ a: "text" }, "set", "/a/b", 1)).toEqual({ a: { b: 1 } });
  });

  it("toggle 取反，未设置时视为 false", () => {
    expect(applyLocalOp({ open: false }, "toggle", "/open")).toEqual({ open: true });
    expect(applyLocalOp({}, "toggle", "/open")).toEqual({ open: true });
    expect(applyLocalOp({ open: true }, "toggle", "/open")).toEqual({ open: false });
  });

  it("add 对数字做加法，对非数字从 0 起算", () => {
    expect(applyLocalOp({ step: 2 }, "add", "/step", 1)).toEqual({ step: 3 });
    expect(applyLocalOp({ step: 2 }, "add", "/step", -1)).toEqual({ step: 1 });
    expect(applyLocalOp({}, "add", "/step", 1)).toEqual({ step: 1 });
    expect(applyLocalOp({ step: "x" }, "add", "/step", 1)).toEqual({ step: 1 });
  });

  it("非法 op 或 path 原样返回", () => {
    const before = { a: 1 };
    expect(applyLocalOp(before, "eval", "/a", 2)).toEqual({ a: 1 });
    expect(applyLocalOp(before, "set", "a", 2)).toEqual({ a: 1 });
    expect(applyLocalOp(before, "set", "", 2)).toEqual({ a: 1 });
  });

  it("支持 ~0 / ~1 转义", () => {
    expect(applyLocalOp({}, "set", "/a~1b", 1)).toEqual({ "a/b": 1 });
    expect(applyLocalOp({}, "set", "/a~0b", 1)).toEqual({ "a~b": 1 });
  });
});

describe("本地动作按钮", () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  function renderButton(props: Record<string, unknown>, ctx: Record<string, unknown>): HTMLButtonElement {
    act(() => {
      root.render(
        // A2uiNodeProps 的 ctx 由渲染器注入，这里直接给最小可用形状
        <A2uiButton
          id="btn"
          component="Button"
          props={props}
          childNodes={[]}
          ctx={ctx as never}
        />,
      );
    });
    const button = container.querySelector("button");
    if (!button) throw new Error("按钮没有渲染出来");
    return button;
  }

  it("点击只调 localAction，不调 submit", () => {
    const localAction = vi.fn();
    const submit = vi.fn();
    const button = renderButton(
      { label: "下一步", action: { kind: "local", op: "add", path: "/step", value: 1 } },
      { dataModel: {}, localAction, submit, canSubmit: true, surfaceId: "s1", revision: 1 },
    );
    expect(button.disabled).toBe(false);
    act(() => {
      button.click();
    });
    expect(localAction).toHaveBeenCalledWith({ op: "add", path: "/step", value: 1 });
    expect(submit).not.toHaveBeenCalled();
  });

  it("本地按钮不受 canSubmit=false 影响（它不需要提交通道）", () => {
    const localAction = vi.fn();
    const button = renderButton(
      { label: "展开", action: { kind: "local", op: "toggle", path: "/open" } },
      { dataModel: {}, localAction, submit: null, canSubmit: false, submitHint: "界面已更新" },
    );
    expect(button.disabled).toBe(false);
    act(() => {
      button.click();
    });
    expect(localAction).toHaveBeenCalledWith({ op: "toggle", path: "/open", value: undefined });
  });

  it("没有本地通道时禁用（预览模式）", () => {
    const button = renderButton(
      { label: "下一步", action: { kind: "local", op: "add", path: "/step", value: 1 } },
      { dataModel: {} },
    );
    expect(button.disabled).toBe(true);
  });

  it("提交型按钮仍走 submit（回归：加 kind 之后原通路不变）", () => {
    const submit = vi.fn();
    const localAction = vi.fn();
    const button = renderButton(
      { label: "确认", action: { name: "confirm", context: { plan: "B" } } },
      { dataModel: {}, submit, localAction, canSubmit: true, surfaceId: "s1", revision: 2 },
    );
    expect(button.disabled).toBe(false);
    act(() => {
      button.click();
    });
    expect(submit).toHaveBeenCalledTimes(1);
    expect(submit.mock.calls[0]![0]).toMatchObject({
      surfaceId: "s1",
      componentId: "btn",
      revision: 2,
      actionName: "confirm",
      context: { plan: "B" },
    });
    expect(localAction).not.toHaveBeenCalled();
  });
});
