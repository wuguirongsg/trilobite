import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import "../src/App.css";
import "./a2ui-radix-preview.css";
import { A2uiSurfaceCard } from "../src/components/a2ui/A2uiSurface";
import { buildIdempotencyKey, useSurfaceActionStore } from "../src/components/a2ui/submit";
import { useThemeStore } from "../src/stores/themeStore";
import { trialSnapshot } from "./a2ui-radix-fixture";

// 独立预览固定使用浅色，避免开发者本地持久化的应用暗色偏好影响对照。
document.documentElement.classList.remove("dark");

function Preview() {
  const [submitted, setSubmitted] = useState("");

  useEffect(() => {
    useThemeStore.getState().setA2uiThemeMode("content");
    useSurfaceActionStore.getState().setSubmit((request) => {
      const value = request.context.selected;
      setSubmitted(Array.isArray(value) ? value.join("、") : String(value ?? ""));
      const previous = useSurfaceActionStore.getState().submittedKeys;
      useSurfaceActionStore.getState().setSubmittedKeys(new Set([
        ...previous,
        buildIdempotencyKey(request.surfaceId, request.componentId, request.revision, request.actionName),
      ]));
    });
    return () => {
      useSurfaceActionStore.getState().setSubmit(null);
      useSurfaceActionStore.getState().setSubmittedKeys(new Set());
    };
  }, []);

  return (
    <main className="radix-preview">
      <header className="radix-preview-header">
        <p className="radix-preview-eyebrow">A2UI / 交互基础件预览</p>
        <h1>Radix + 项目主题</h1>
        <p>页签、单选动作和多选操作使用 Radix Primitives。间距、文字、色彩仍由 Trilobite 的主题令牌控制。</p>
      </header>
      <div className="radix-preview-content">
        <A2uiSurfaceCard snapshot={trialSnapshot} />
        <p className="radix-preview-status" role="status">
          {submitted ? `本地预览已选择：${submitted}` : "预览中的选择只更新本页，不会发送给 Agent。"}
        </p>
      </div>
    </main>
  );
}

const root = document.getElementById("root");
if (root) createRoot(root).render(<Preview />);
