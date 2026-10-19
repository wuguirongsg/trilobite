// @vitest-environment jsdom

/** A2UI 远端只读数据绑定（REQ-114）前端侧。
 *
 * 这一层要守住的不是"能不能取到数"，而是三条纪律：
 * 1) 取数不发起 run、不产生会话消息（与 local 动作同一纪律）；
 * 2) 同一 URL 在去重窗口内只打一次接口；
 * 3) 失败给可读原因，不白屏、不静默成空值。
 */

import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.hoisted(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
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

const requestSidecarJson = vi.fn();
vi.mock("../../lib/sidecar", () => ({
  theSidecarForTest: {},
  resolveSidecarPort: async () => 41000,
  requestSidecarJson: (...args: unknown[]) => requestSidecarJson(...args),
}));

import {
  isRemoteBinding,
  resetResourceCacheForTests,
  resourceRows,
  selectFrom,
} from "./resourceBinding";

const PAYLOAD = {
  source: { url: "https://api.open-meteo.com/v1/forecast", host: "api.open-meteo.com" },
  fetched_at: "2026-10-19T03:00:00+08:00",
  cached: false,
  age_seconds: 0,
  ttl_seconds: 600,
  data: {
    current: { temperature_2m: 26.1 },
    daily: [
      { date: "2026-10-19", max: 29 },
      { date: "2026-10-20", max: 31 },
    ],
  },
};

beforeEach(() => {
  resetResourceCacheForTests();
  requestSidecarJson.mockReset();
  requestSidecarJson.mockResolvedValue(PAYLOAD);
});

afterEach(() => {
  vi.clearAllTimers();
});

describe("绑定形态识别", () => {
  it("字面量与本地绑定都不算远端绑定——它们不该触发任何请求", () => {
    expect(isRemoteBinding("24℃")).toBe(false);
    expect(isRemoteBinding({ path: "/temp" })).toBe(false);
    expect(isRemoteBinding([["a", "b"]])).toBe(false);
    expect(isRemoteBinding(undefined)).toBe(false);
  });

  it("只有带非空 source 的对象才算远端绑定", () => {
    expect(isRemoteBinding({ source: "https://example.com/x.json" })).toBe(true);
    expect(isRemoteBinding({ source: "" })).toBe(false);
  });
});

describe("JSON Pointer 取值", () => {
  it("支持嵌套对象与数组下标", () => {
    expect(selectFrom(PAYLOAD.data, "/current/temperature_2m")).toBe(26.1);
    expect(selectFrom(PAYLOAD.data, "/daily/1/max")).toBe(31);
  });

  it("省略 select 时返回整份数据", () => {
    expect(selectFrom(PAYLOAD.data, undefined)).toBe(PAYLOAD.data);
  });

  it("路径不存在返回 undefined，而不是抛错或返回半截数据", () => {
    expect(selectFrom(PAYLOAD.data, "/current/nope")).toBeUndefined();
    expect(selectFrom(PAYLOAD.data, "/daily/9/max")).toBeUndefined();
    expect(selectFrom("scalar", "/a")).toBeUndefined();
  });
});

describe("二维表转换", () => {
  it("数组的数组直接成行", () => {
    expect(resourceRows([["深圳", "26"]])).toEqual([["深圳", "26"]]);
  });

  it("对象数组按自身键序取值——接口返回的最常见形态", () => {
    expect(resourceRows(PAYLOAD.data && [{ a: 1, b: 2 }])).toEqual([["1", "2"]]);
  });

  it("标量数组每项一行", () => {
    expect(resourceRows(["甲", "乙"])).toEqual([["甲"], ["乙"]]);
  });

  it("形状不是数组时返回 null，让调用方给出可读说明而不是渲染成半边表", () => {
    expect(resourceRows({ a: 1 })).toBeNull();
    expect(resourceRows("text")).toBeNull();
  });
});

describe("取数与去重", () => {
  it("同一 URL 在去重窗口内只打一次接口", async () => {
    const { loadResource } = await import("./resourceBinding");
    const first = await loadResource("https://api.open-meteo.com/v1/forecast", "/current/temperature_2m");
    const second = await loadResource("https://api.open-meteo.com/v1/forecast", "/daily/0/max");
    expect(first.status).toBe("ready");
    expect(second.status).toBe("ready");
    // 两个不同 select 共用同一次请求：select 是本地裁剪，不该各自取数
    expect(requestSidecarJson).toHaveBeenCalledTimes(1);
    expect(requestSidecarJson.mock.calls[0]![1]).toContain("/a2ui/resource?url=");
  });

  it("并发调用合并成同一个在途请求", async () => {
    const { loadResource } = await import("./resourceBinding");
    await Promise.all([
      loadResource("https://api.open-meteo.com/v1/forecast"),
      loadResource("https://api.open-meteo.com/v1/forecast"),
      loadResource("https://api.open-meteo.com/v1/forecast"),
    ]);
    expect(requestSidecarJson).toHaveBeenCalledTimes(1);
  });

  it("失败返回可读原因，不抛异常", async () => {
    requestSidecarJson.mockRejectedValueOnce(new Error("不允许访问内网地址"));
    const { loadResource } = await import("./resourceBinding");
    const state = await loadResource("http://127.0.0.1:8080/x");
    expect(state.status).toBe("error");
    if (state.status === "error") expect(state.message).toContain("内网");
  });

  it("取数路径里没有任何会话/运行入口——不发起 run、不新增消息", async () => {
    const source = await import("./resourceBinding");
    const text = Object.values(source)
      .filter((value) => typeof value === "function")
      .map((value) => value.toString())
      .join("\n");
    for (const forbidden of ["postSidecar", "/chat", "submit", "run_chat"]) {
      expect(text).not.toContain(forbidden);
    }
  });
});

describe("组件侧渲染", () => {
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

  it("Stat 远端绑定最终显示取回的值，并标注来源与查询时刻", async () => {
    const { A2uiStat } = await import("./components/expressive");
    const props = {
      id: "s",
      component: "Stat",
      props: {
        value: { source: "https://api.open-meteo.com/v1/forecast", select: "/current/temperature_2m" },
        label: "气温",
      },
      childNodes: [],
      ctx: { dataModel: {} },
    };
    await act(async () => {
      root.render(<A2uiStat {...(props as unknown as import("./catalog").A2uiNodeProps)} />);
    });
    // 等取数 resolve 后的一轮渲染
    await act(async () => {
      await Promise.resolve();
    });
    const text = container.textContent ?? "";
    expect(text).toContain("26.1");
    expect(text).toContain("api.open-meteo.com");
    expect(text).toContain("2026-10-19");
  });
});
