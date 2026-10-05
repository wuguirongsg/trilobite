/** Same synthetic fixture, isolated documents: Themes CSS never reaches the app frame. */
import { useState } from "react";
import { createRoot } from "react-dom/client";
import "./a2ui-radix-themes-trial.css";
import { trialSnapshot } from "./a2ui-radix-fixture";

type Appearance = "light" | "dark";
type Scaling = "90%" | "95%" | "100%";

function Comparison() {
  const [appearance, setAppearance] = useState<Appearance>("light");
  const [scaling, setScaling] = useState<Scaling>("95%");
  return (
    <main className="themes-trial-page">
      <header className="themes-trial-header">
        <div>
          <h1>同一份内容，比较现有主题与 Radix Themes</h1>
          <p>两个预览都使用 8 行任务、6 个下一步选项和 3 个多选关注点；Themes 样式只加载在右侧独立页面。</p>
        </div>
        <div className="themes-trial-controls">
          <label>外观
            <select value={appearance} onChange={(event) => setAppearance(event.target.value as Appearance)}>
              <option value="light">浅色</option>
              <option value="dark">深色</option>
            </select>
          </label>
          <label>密度
            <select value={scaling} onChange={(event) => setScaling(event.target.value as Scaling)}>
              <option value="90%">90%</option>
              <option value="95%">95%</option>
              <option value="100%">100%</option>
            </select>
          </label>
        </div>
      </header>
      <div className="themes-trial-grid">
        <section className="themes-trial-panel" aria-label="现有 A2UI">
          <div className="themes-trial-panel-head"><strong>现有 A2UI</strong><span>自有主题令牌 + Radix Primitives</span></div>
          <iframe title="现有 A2UI" src={`?view=current&appearance=${appearance}`} />
        </section>
        <section className="themes-trial-panel" aria-label="Radix Themes 候选">
          <div className="themes-trial-panel-head"><strong>Radix Themes 候选</strong><span>jade / sage · small radius · {scaling}</span></div>
          <iframe title="Radix Themes 候选" src={`?view=themes&appearance=${appearance}&scaling=${encodeURIComponent(scaling)}`} />
        </section>
      </div>
      <p className="themes-trial-note">这是开发期视觉对照，不读取会话数据，也不会提交 Agent 动作。左侧是实际 A2UI 渲染器；右侧用 Radix Themes 组件重排同一份样本。</p>
    </main>
  );
}

async function renderFrame(view: "current" | "themes", appearance: Appearance, scaling: Scaling) {
  const root = document.getElementById("root");
  if (!root) return;
  if (view === "current") {
    await import("../src/App.css");
    const [{ A2uiSurfaceCard }, { useThemeStore }, { useSurfaceActionStore }] = await Promise.all([
      import("../src/components/a2ui/A2uiSurface"),
      import("../src/stores/themeStore"),
      import("../src/components/a2ui/submit"),
    ]);
    document.documentElement.classList.toggle("dark", appearance === "dark");
    document.body.className = "themes-trial-frame-current";
    useThemeStore.getState().setA2uiThemeMode("content");
    useSurfaceActionStore.getState().setSubmit(() => {});
    createRoot(root).render(<A2uiSurfaceCard snapshot={trialSnapshot} />);
    return;
  }
  await import("@radix-ui/themes/styles.css");
  const { RadixThemesView } = await import("./a2ui-radix-themes-view");
  document.body.className = "themes-trial-frame-candidate";
  createRoot(root).render(<RadixThemesView appearance={appearance} scaling={scaling} />);
}

const params = new URLSearchParams(location.search);
const view = params.get("view");
const appearance: Appearance = params.get("appearance") === "dark" ? "dark" : "light";
const scaling: Scaling = params.get("scaling") === "100%" ? "100%" : params.get("scaling") === "90%" ? "90%" : "95%";
const root = document.getElementById("root");
if (view === "current" || view === "themes") {
  void renderFrame(view, appearance, scaling);
} else if (root) {
  createRoot(root).render(<Comparison />);
}
