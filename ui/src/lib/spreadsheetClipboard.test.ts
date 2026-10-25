import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/**
 * 复制桥的单元测试（REQ-DOCCOPY）。
 *
 * 测试环境是 node，没有真实 DOM：这里用最小的 document stub 捕获注册的监听，
 * 直接驱动 handler，验证「读到选区文本 / 有 DOM 选区不接管 / 实例销毁后静默」
 * 这三条我们必须自己保证的契约。真机 ⌘C 是否被原生菜单吞掉不在此覆盖。
 */

const clipboardMock = vi.hoisted(() => ({ writeText: vi.fn() }));

class FakeTable {
  ctx?: { getSelectedData?: () => { text?: string } | null };

  loadData(): void {}

  draw(): void {}

  destroy(): void {}
}

vi.mock("@tauri-apps/plugin-clipboard-manager", () => clipboardMock);
vi.mock("e-virt-table", () => ({ default: FakeTable, EVirtTable: FakeTable }));

type Handler = (event: never) => void;

const handlers = new Map<string, Handler>();
const documentStub = {
  addEventListener: (type: string, handler: Handler) => {
    handlers.set(type, handler);
  },
  removeEventListener: (type: string) => {
    handlers.delete(type);
  },
};

function makeCopyEvent(setData: (type: string, data: string) => void) {
  const event = new Event("copy", { cancelable: true });
  Object.defineProperty(event, "clipboardData", { value: { setData } });
  return event as unknown as ClipboardEvent;
}

function dispatchCopy(setData: (type: string, data: string) => void) {
  const handler = handlers.get("copy");
  if (!handler) throw new Error("copy listener not installed");
  const event = makeCopyEvent(setData);
  handler(event as never);
  return event;
}

const created: FakeTable[] = [];
let disposeBridge: (() => void) | null = null;

function makeTable(text?: string): FakeTable {
  const table = new FakeTable();
  table.ctx = { getSelectedData: () => ({ text }) };
  created.push(table);
  return table;
}

async function install(): Promise<void> {
  const { installSpreadsheetClipboard } = await import("./spreadsheetClipboard");
  disposeBridge = await installSpreadsheetClipboard();
}

beforeEach(() => {
  handlers.clear();
  clipboardMock.writeText.mockReset();
  // node 环境没有 window；模块通过 window.getSelection 判断 DOM 选区，这里补一个等价引用。
  (globalThis as Record<string, unknown>).window = globalThis;
  (globalThis as Record<string, unknown>).document = documentStub;
  delete (globalThis as Record<string, unknown>).getSelection;
});

afterEach(() => {
  disposeBridge?.();
  disposeBridge = null;
  for (const table of created.splice(0)) table.destroy();
  delete (globalThis as Record<string, unknown>).document;
  delete (globalThis as Record<string, unknown>).getSelection;
});

describe("installSpreadsheetClipboard", () => {
  it("框选单元格后，copy 事件把 Tab 分列的选区文本写进剪贴板", async () => {
    await install();

    const table = makeTable("A\tB\rC\tD");
    table.loadData();

    const setData = vi.fn();
    const event = dispatchCopy(setData);

    expect(setData).toHaveBeenCalledWith("text/plain", "A\tB\rC\tD");
    expect(event.defaultPrevented).toBe(true);
  });

  it("页面已有 DOM 文本选区时不接管，保留浏览器默认复制", async () => {
    await install();

    const table = makeTable("A\tB");
    table.loadData();
    (globalThis as Record<string, unknown>).getSelection = () => ({
      isCollapsed: false,
      toString: () => "文档正文的一段话",
    });

    const setData = vi.fn();
    const event = dispatchCopy(setData);

    expect(setData).not.toHaveBeenCalled();
    expect(event.defaultPrevented).toBe(false);
  });

  it("未框选（库返回单个空格占位）时不复制", async () => {
    await install();

    const table = makeTable(" ");
    table.draw();

    const setData = vi.fn();
    const event = dispatchCopy(setData);

    expect(setData).not.toHaveBeenCalled();
    expect(event.defaultPrevented).toBe(false);
  });

  it("表格销毁后不再读到上一份文件的旧选区", async () => {
    await install();

    const table = makeTable("OLD\tDATA");
    table.loadData();
    table.destroy();

    const setData = vi.fn();
    const event = dispatchCopy(setData);

    expect(setData).not.toHaveBeenCalled();
    expect(event.defaultPrevented).toBe(false);
  });

  it("⌘C keydown 作为兜底走剪贴板插件写入", async () => {
    await install();

    const table = makeTable("A\tB");
    table.loadData();

    const handler = handlers.get("keydown");
    if (!handler) throw new Error("keydown listener not installed");
    handler({
      defaultPrevented: false,
      metaKey: true,
      ctrlKey: false,
      altKey: false,
      shiftKey: false,
      key: "c",
    } as never);

    expect(clipboardMock.writeText).toHaveBeenCalledWith("A\tB");
  });

  it("卸载后不再响应复制", async () => {
    await install();
    disposeBridge?.();
    disposeBridge = null;

    const table = makeTable("A\tB");
    table.loadData();

    expect(handlers.get("copy")).toBeUndefined();
  });
});
