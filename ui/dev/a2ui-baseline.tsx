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
import { formSamples } from "./a2ui-form-fixtures";

const params = new URLSearchParams(location.search);
const sampleKey = params.get("sample") ?? "news";
const appearance = params.get("appearance") === "dark" ? "dark" : "light";

document.documentElement.classList.toggle("dark", appearance === "dark");

const snapshot = formSamples[sampleKey] ?? baselineSamples[sampleKey] ?? baselineSamples.news;

const mountedAt = performance.now();

function BaselineFrame() {
  useEffect(() => {
    useThemeStore.getState().setA2uiThemeMode("content");
    useSurfaceActionStore.getState().setSubmit(() => {});
    // 供基线与回归脚本读取：surface 首次挂载耗时（毫秒）。
    (window as unknown as { __a2uiMountMs?: number }).__a2uiMountMs = performance.now() - mountedAt;
    return () => {
      useSurfaceActionStore.getState().setSubmit(null);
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
