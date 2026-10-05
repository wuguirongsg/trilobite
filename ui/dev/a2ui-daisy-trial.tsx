/** Dev-only comparison. Daisy CSS stays inside its own iframe. */
import { useState } from "react";
import { createRoot } from "react-dom/client";
import "./a2ui-daisy-trial.css";
import { trialSnapshot } from "./a2ui-daisy-fixture";

type View = "current" | "skin" | "composed";

function ComparisonPage() {
  const [candidate, setCandidate] = useState<"skin" | "composed">("composed");
  return (
    <main className="trial-page">
      <header className="trial-page-header">
        <div>
          <p className="trial-kicker">A2UI / 主题模板实验</p>
          <h1>同一份内容，三种呈现</h1>
          <p className="trial-page-intro">固定的 8 项任务与 6 个选项。右侧可切换，只看样式的收益，或同时看结构编排的收益。</p>
        </div>
        <div className="trial-switch" role="group" aria-label="候选呈现方式">
          <button type="button" aria-pressed={candidate === "skin"} onClick={() => setCandidate("skin")}>仅套主题</button>
          <button type="button" aria-pressed={candidate === "composed"} onClick={() => setCandidate("composed")}>主题 + 编排</button>
        </div>
      </header>
      <div className="trial-columns">
        <section className="trial-panel" aria-label="当前 A2UI">
          <div className="trial-panel-heading"><span className="trial-index">01</span><div><h2>当前 A2UI</h2><p>现有组件与 technical 主题</p></div></div>
          <iframe title="当前 A2UI" src="?view=current" />
        </section>
        <section className="trial-panel" aria-label="daisyUI 候选">
          <div className="trial-panel-heading"><span className="trial-index trial-index-accent">02</span><div><h2>{candidate === "skin" ? "daisyUI · 仅套主题" : "daisyUI · 主题 + 编排"}</h2><p>{candidate === "skin" ? "相同信息顺序，使用 daisyUI 组件外观" : "相同信息，调整了信息层级和分组"}</p></div></div>
          <iframe key={candidate} title="daisyUI 候选" src={`?view=${candidate}`} />
        </section>
      </div>
      <p className="trial-footnote">本页是独立预览，选择操作不会提交到 Agent。候选使用 daisyUI 4 的 corporate 主题；正式 A2UI 渲染器暂未切换。</p>
    </main>
  );
}

async function renderView(view: View) {
  const root = document.getElementById("root");
  if (!root) return;
  if (view === "current") {
    await import("../src/App.css");
    const [{ A2uiSurfaceCard }, { useThemeStore }, { useSurfaceActionStore }] = await Promise.all([
      import("../src/components/a2ui/A2uiSurface"),
      import("../src/stores/themeStore"),
      import("../src/components/a2ui/submit"),
    ]);
    useThemeStore.getState().setA2uiThemeMode("content");
    useSurfaceActionStore.getState().setSubmit(() => {});
    document.body.className = "trial-frame-current";
    createRoot(root).render(<A2uiSurfaceCard snapshot={trialSnapshot} />);
    return;
  }
  await Promise.all([
    import("daisyui/dist/styled.css"),
    import("daisyui/dist/themes.css"),
  ]);
  const { DaisyDecisionView } = await import("./a2ui-daisy-view");
  document.documentElement.dataset.theme = "corporate";
  document.body.className = "trial-frame-daisy";
  createRoot(root).render(<DaisyDecisionView composed={view === "composed"} />);
}

const rawView = new URLSearchParams(location.search).get("view");
if (rawView === "current" || rawView === "skin" || rawView === "composed") {
  void renderView(rawView);
} else {
  const root = document.getElementById("root");
  if (root) createRoot(root).render(<ComparisonPage />);
}
