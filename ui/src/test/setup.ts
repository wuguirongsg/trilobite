/**
 * 测试环境的 localStorage 兜底。
 *
 * Node 24 在没有 `--localstorage-file` 时把 `globalThis.localStorage` 定义成一个
 * 返回 undefined 的 getter，会遮住 jsdom 注入的那份：模块初始化与测试断言都会
 * 读到 undefined，表现为 `Cannot read properties of undefined (reading 'getItem')`。
 *
 * 这里只在缺失时补一个内存实现，行为与浏览器 localStorage 一致（值按字符串存、
 * 键不存在返回 null）。生产代码不依赖它——那边仍有各自的 `typeof` 防御。
 */
const existing = (() => {
  try {
    return (globalThis as { localStorage?: unknown }).localStorage;
  } catch {
    return undefined;
  }
})();

if (!existing) {
  const store = new Map<string, string>();
  const localStorageStub = {
    getItem: (key: string) => (store.has(String(key)) ? store.get(String(key))! : null),
    setItem: (key: string, value: string) => {
      store.set(String(key), String(value));
    },
    removeItem: (key: string) => {
      store.delete(String(key));
    },
    clear: () => {
      store.clear();
    },
    key: (index: number) => Array.from(store.keys())[index] ?? null,
    get length() {
      return store.size;
    },
  };
  Object.defineProperty(globalThis, "localStorage", {
    configurable: true,
    writable: true,
    value: localStorageStub,
  });
}
