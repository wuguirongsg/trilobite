/** R0 基线截图页：按 query 渲染四类固定样本之一，供无头截图与人工核对。
 *
 * 例：/a2ui-baseline.html?sample=news&appearance=dark
 * 只读：不读取真实会话，也不向 Agent 提交动作。
 */
import { useEffect } from "react";
import { createRoot } from "react-dom/client";
import "../src/App.css";
import { A2uiSurfaceCard } from "../src/components/a2ui/A2uiSurface";
import { useSurfaceActionStore } from "../src/components/a2ui/submit";
import { useThemeStore } from "../src/stores/themeStore";
import { baselineSamples } from "./a2ui-baseline-fixtures";
import { formSamples, formStateSeeds } from "./a2ui-form-fixtures";
import { cleanroomSample } from "./a2ui-cleanroom-fixture";

const params = new URLSearchParams(location.search);
const sampleKey = params.get("sample") ?? "news";
const appearance = params.get("appearance") === "dark" ? "dark" : "light";
// 开发期状态样本用：提交通道挂起，用来观察 Button 的「提交中」形制（R3-3）。
const holdSubmit = params.get("holdSubmit") === "1";
// R1 隔离测试用：在 surface 外面渲染一小段「应用外壳代理」，用真实的应用类名
// （titlebar / agent-md / code / strong / 带 border 的输入框）来暴露全局样式污染。
const withShell = params.get("shell") === "1";

document.documentElement.classList.toggle("dark", appearance === "dark");
// R1 试点用 `themeStore.resolved` 决定 Themes 的 appearance；开发页直接切 class，
// 这里把 store 字段同步成同一状态，避免「class 是暗色、Themes 还是亮色」的假象。
useThemeStore.setState({ resolved: appearance });

const themeOverride = params.get("theme");
const baseSnapshot = sampleKey === "cleanroom" ? cleanroomSample : formSamples[sampleKey] ?? baselineSamples[sampleKey] ?? baselineSamples.news;
// 开发期用 ?theme=neutral|editorial|technical|playful 覆盖风格档，便于字体配对对照
const snapshot = themeOverride ? { ...baseSnapshot, themeId: themeOverride } : baseSnapshot;

const mountedAt = performance.now();

/** 应用外壳代理：故意只用 App.css 已有的类名与原生元素，
 *  这样任何全局重置/变量污染都会在计算样式里露出来。 */
function ShellSurrogate() {
  return (
    <div className="shell-surrogate">
      <header className="app-titlebar">
        <span className="font-medium">Trilobite</span>
        <span className="text-2xs">main · 就绪</span>
      </header>
      <div className="agent-md" style={{ padding: 12 }}>
        <p>
          壳层正文：<strong>加粗</strong>、<em>斜体</em>、<code>code()</code>、
          <kbd>Ctrl</kbd> 与 <small>小字</small>。
        </p>
        <blockquote>引用块</blockquote>
        <dl>
          <dt>字段</dt>
          <dd>值</dd>
        </dl>
      </div>
      <div style={{ display: "flex", gap: 8, padding: 12, alignItems: "center" }}>
        <button type="button" className="border border-outline-variant px-3 py-1">
          壳层按钮
        </button>
        <input className="border" defaultValue="壳层输入" aria-label="壳层输入" />
      </div>
    </div>
  );
}

function BaselineFrame() {
  useEffect(() => {
    useThemeStore.getState().setA2uiThemeMode("content");
    // 挂起时提交永不 resolve：按钮停在「提交中」，便于截图与量测。
    useSurfaceActionStore.getState().setSubmit(holdSubmit ? () => new Promise<void>(() => {}) : () => {});
    // 状态样本：已提交幂等键 / 最新修订——只在对应样本上播种，不影响其它样本。
    const seed = formStateSeeds[sampleKey];
    useSurfaceActionStore.getState().setSubmittedKeys(new Set(seed?.submittedKeys ?? []));
    useSurfaceActionStore.getState().setLatestRevisions(seed?.latestRevisions ?? {});
    // 供基线与回归脚本读取：surface 首次挂载耗时（毫秒）。
    (window as unknown as { __a2uiMountMs?: number }).__a2uiMountMs = performance.now() - mountedAt;
    return () => {
      useSurfaceActionStore.getState().setSubmit(null);
      useSurfaceActionStore.getState().setSubmittedKeys(new Set());
      useSurfaceActionStore.getState().setLatestRevisions({});
    };
  }, []);

  return (
    <main className="a2ui-baseline-frame" style={{ padding: 16 }}>
      {withShell ? <ShellSurrogate /> : null}
      <A2uiSurfaceCard snapshot={snapshot} />
    </main>
  );
}

const root = document.getElementById("root");
if (root) createRoot(root).render(<BaselineFrame />);
