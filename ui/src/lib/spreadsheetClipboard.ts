import { writeText } from "@tauri-apps/plugin-clipboard-manager";

/**
 * 表格预览的复制桥（REQ-DOCCOPY）。
 *
 * file-viewer 的 xlsx/ods 渲染器用 e-virt-table，而它把单元格画在 **canvas** 上：
 * 文字不在 DOM 里，所以既选不中、也复制不到。同时它自带的 ⌘C 处理只在
 * `canSelect`（文字选择模式）下执行，而区域选择一开启 `canSelect` 就是 false，
 * 因此预览里按 ⌘C 什么也不会发生。
 *
 * 这里不去改依赖，而是拿到 EVirtTable 实例后直接读它的选区数据：
 * `ctx.getSelectedData().text` 已经按 Tab 分列、CR 分行拼好，可以直接粘回 Excel。
 *
 * 三条通路，互不依赖：
 * 1. `copy` 事件——原生菜单的「复制」最终会派发它，能用 event.clipboardData 同步写入；
 * 2. ⌘C/⌃C keydown——万一 copy 事件没到达页面（原生菜单吞键）时的兜底，走剪贴板插件；
 * 3. `copySpreadsheetSelection()`——给界面上的显式按钮用，完全不依赖键盘，
 *    也是诊断入口：能区分「没拿到表格实例」和「没框选」。
 */

interface SelectedData {
  text?: string;
  xArr?: number[];
  yArr?: number[];
}

interface GridContext {
  getSelectedData?: () => SelectedData | null;
}

interface GridInstance {
  ctx?: GridContext;
}

type AnyFunction = (...args: unknown[]) => unknown;

/** 复制结果：给按钮回显与排查用，把「拿不到实例」和「没有选区」分开。 */
export type CopyResult =
  | { ok: true; cells: number }
  | { ok: false; reason: "no_table" | "no_selection" | "clipboard_failed" };

/** 同时打开的预览可能不止一个；只保留最近几个实例，并跳过已销毁的。 */
const TRACKED_LIMIT = 4;
const tracked: GridInstance[] = [];
let listenerCount = 0;
let prototypePatched = false;

function rememberInstance(instance: GridInstance): void {
  if (tracked[0] === instance) return;
  const existing = tracked.indexOf(instance);
  if (existing >= 0) tracked.splice(existing, 1);
  tracked.unshift(instance);
  if (tracked.length > TRACKED_LIMIT) tracked.length = TRACKED_LIMIT;
}

function forgetInstance(instance: GridInstance): void {
  const index = tracked.indexOf(instance);
  if (index >= 0) tracked.splice(index, 1);
}

/**
 * 读取当前框选区域的文本。
 * 没有选区时 e-virt-table 的 getSelectedData 会返回单个空格占位，trim 后为空即视为无选区；
 * 实例已销毁时读取可能抛错，直接丢弃该实例并继续看下一个，避免粘出上一份文件的旧内容。
 */
function readSelection(): { text: string; cells: number } {
  for (const instance of [...tracked]) {
    let data: SelectedData | null | undefined;
    try {
      data = instance.ctx?.getSelectedData?.();
    } catch {
      forgetInstance(instance);
      continue;
    }
    const text = data?.text;
    if (typeof text !== "string" || text.trim() === "") continue;
    const cells = (data?.xArr?.length ?? 0) * (data?.yArr?.length ?? 0);
    return { text, cells };
  }
  return { text: "", cells: 0 };
}

/** 页面里已有真实的 DOM 文本选区（docx/pdf 正文等）时不接管，交给浏览器默认复制。 */
function hasDomTextSelection(): boolean {
  if (typeof window === "undefined") return false;
  if (typeof window.getSelection !== "function") return false;
  const selection = window.getSelection();
  return !!selection && !selection.isCollapsed && selection.toString().trim() !== "";
}

function patchPrototype(EVirtTable: unknown): void {
  if (prototypePatched) return;
  const prototype = (EVirtTable as { prototype?: Record<string, unknown> } | null)?.prototype;
  if (!prototype) return;

  const wrap = (name: string, hook: (instance: GridInstance) => void): void => {
    const original = prototype[name];
    if (typeof original !== "function") return;
    prototype[name] = function patched(this: GridInstance, ...args: unknown[]) {
      hook(this);
      return (original as AnyFunction).apply(this, args);
    };
  };

  wrap("loadData", rememberInstance);
  wrap("loadColumns", rememberInstance);
  wrap("draw", rememberInstance);

  const originalDestroy = prototype.destroy;
  if (typeof originalDestroy === "function") {
    prototype.destroy = function patchedDestroy(this: GridInstance, ...args: unknown[]) {
      forgetInstance(this);
      return (originalDestroy as AnyFunction).apply(this, args);
    };
  }

  prototypePatched = true;
}

/** 优先 Tauri 剪贴板插件，失败回退 Web API（与消息复制同一套兜底）。 */
async function copyText(text: string): Promise<boolean> {
  try {
    await writeText(text);
    return true;
  } catch {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // 两条通路都不可用：外部应用打开仍可用作编辑/复制的出口。
      return false;
    }
  }
}

function handleCopyEvent(event: ClipboardEvent): void {
  if (hasDomTextSelection()) return;
  const { text } = readSelection();
  if (!text) return;
  if (!event.clipboardData) {
    event.preventDefault();
    void copyText(text);
    return;
  }
  event.clipboardData.setData("text/plain", text);
  event.preventDefault();
}

function handleKeyDown(event: KeyboardEvent): void {
  if (event.defaultPrevented) return;
  if (!(event.metaKey || event.ctrlKey) || event.altKey || event.shiftKey) return;
  if (event.key.toLowerCase() !== "c") return;
  if (hasDomTextSelection()) return;
  const { text } = readSelection();
  if (!text) return;
  // 不阻止默认行为：让 copy 事件照常派发（它的同步写入更可靠），这里只是兜底。
  void copyText(text);
}

function attachListeners(): () => void {
  listenerCount += 1;
  if (listenerCount === 1) {
    document.addEventListener("copy", handleCopyEvent, true);
    document.addEventListener("keydown", handleKeyDown, true);
  }

  let disposed = false;
  return () => {
    if (disposed) return;
    disposed = true;
    listenerCount -= 1;
    if (listenerCount <= 0) {
      listenerCount = 0;
      document.removeEventListener("copy", handleCopyEvent, true);
      document.removeEventListener("keydown", handleKeyDown, true);
    }
  };
}

/** 是否已经捕获到表格实例（按钮诊断用：false 说明原型桥没命中）。 */
export function hasTrackedTable(): boolean {
  return tracked.length > 0;
}

/**
 * 显式复制当前框选区域。界面按钮直接调它，不经过键盘通路，
 * 因此在「原生菜单占掉 ⌘C」的环境里依然可用。
 */
export async function copySpreadsheetSelection(): Promise<CopyResult> {
  if (tracked.length === 0) return { ok: false, reason: "no_table" };
  const { text, cells } = readSelection();
  if (!text) return { ok: false, reason: "no_selection" };
  const written = await copyText(text);
  if (!written) return { ok: false, reason: "clipboard_failed" };
  return { ok: true, cells };
}

/**
 * 安装复制桥，返回卸载函数。
 *
 * e-virt-table 只在表格预览里用得上，所以按需动态加载（约 250KB minified），
 * 不因为打开任何文件就把这份体积带进主包。构造器拿不到时静默降级：
 * 预览照常可看，复制走不通还有「用外部应用打开」这条路。
 */
export async function installSpreadsheetClipboard(): Promise<() => void> {
  const detach = attachListeners();
  try {
    const loaded = (await import("e-virt-table")) as unknown as {
      default?: unknown;
      EVirtTable?: unknown;
    };
    patchPrototype(loaded?.default ?? loaded?.EVirtTable ?? loaded);
  } catch {
    // 拿不到构造器时 readSelection 永远为空，等同未安装。
  }
  return detach;
}
