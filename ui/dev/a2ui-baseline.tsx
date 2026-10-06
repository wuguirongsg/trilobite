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

const params = new URLSearchParams(location.search);
const sampleKey = params.get("sample") ?? "news";
const appearance = params.get("appearance") === "dark" ? "dark" : "light";
// 开发期状态样本用：提交通道挂起，用来观察 Button 的「提交中」形制（R3-3）。
const holdSubmit = params.get("holdSubmit") === "1";

document.documentElement.classList.toggle("dark", appearance === "dark");

const snapshot = formSamples[sampleKey] ?? baselineSamples[sampleKey] ?? baselineSamples.news;

const mountedAt = performance.now();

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
      <A2uiSurfaceCard snapshot={snapshot} />
    </main>
  );
}

const root = document.getElementById("root");
if (root) createRoot(root).render(<BaselineFrame />);
