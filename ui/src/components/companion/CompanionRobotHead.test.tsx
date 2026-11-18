// @vitest-environment jsdom
import { renderToStaticMarkup } from "react-dom/server";
import type { RootState } from "@react-three/fiber";
import { beforeEach, describe, expect, it, vi } from "vitest";
import CompanionRobot from "./CompanionRobot";

beforeEach(() => {
  // jsdom 没有 matchMedia：组件用它读「减少动效」偏好。
  vi.stubGlobal("matchMedia", () => ({ matches: false }));
});

// 与 CompanionRobot.test.tsx 同一套替身：DOM 服务端渲染画不出 Three 图元，
// 这里保留场景子节点让真实组件/hooks 跑起来，只把 GPU 对象留在 HTML 外。
vi.mock("react/jsx-dev-runtime", async (importOriginal) => {
  const runtime = await importOriginal<typeof import("react/jsx-dev-runtime")>();
  return {
    ...runtime,
    jsxDEV: (...args: Parameters<typeof runtime.jsxDEV>) => {
      const [type, props, ...rest] = args;
      const primitive = typeof type === "string" && /^(mesh|group)$|(?:Light|Geometry|Material)$/.test(type);
      return runtime.jsxDEV(primitive ? runtime.Fragment : type,
        primitive ? { children: (props as { children?: React.ReactNode }).children } : props, ...rest);
    },
  };
});
vi.mock("@react-three/fiber", () => ({
  Canvas: ({ children }: { children: React.ReactNode }) => children,
  useFrame: (_callback: (state: RootState) => void, _priority = 0) => {},
  useThree: () => ({}),
}));
vi.mock("@tauri-apps/api/event", () => ({ listen: vi.fn() }));
vi.mock("./companionVoiceScreen", () => ({ paintVoiceStatus: vi.fn(), paintGlassSheen: vi.fn(),
  VOICE_INSET: { cx: 304, cy: 58, width: 118, height: 72, scale: 0.4 } }));

/**
 * 头部变体（REQ-ROBOT-HEADER）：工作台标题栏里只该有一块屏和一个轻点命中区。
 * 窗口拖动层与屏幕菜单是挂件态的东西，带进标题栏会抢掉拖动与点击。
 */
describe("robot head variant", () => {
  function render(variant?: "full" | "head") {
    return renderToStaticMarkup(
      <CompanionRobot
        onExpand={() => {}}
        onVoice={() => {}}
        onShowBubble={() => {}}
        voiceState="idle"
        variant={variant}
      />,
    );
  }

  it("head：只留屏幕命中区，不挂窗口拖动层", () => {
    const html = render("head");
    expect(html).toContain("companion-robot--head");
    expect(html).toContain("companion-robot__head-hit");
    expect(html).not.toContain("companion-robot__drag");
  });

  it("full：保持挂件全身，拖动层在、头部命中区不在", () => {
    const html = render();
    expect(html).not.toContain("companion-robot--head");
    expect(html).not.toContain("companion-robot__head-hit");
    expect(html).toContain("companion-robot__drag");
  });
});
