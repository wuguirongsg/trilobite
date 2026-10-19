import { renderToStaticMarkup } from "react-dom/server";
import { beforeAll, describe, expect, it } from "vitest";
import { useI18n } from "../../i18n";
import { MessageBubble } from "../agent/MessageBubble";
import {
  appendUiSurfaceSnapshot,
  applyToolStart,
  applyToolEnd,
  parseUiSurface,
  RENDER_UI_TOOL,
  shouldRenderToolBlock,
} from "../agent/streamBlocks";
import type { Message } from "../agent/types";

beforeAll(() => {
  useI18n.setState({ locale: "zh-CN" });
});

const SURFACE_OUTPUT = JSON.stringify({
  ok: true,
  ui_surface: {
    surface_id: "deploy_plan",
    revision: 1,
    catalog_id: "https://trilobite.app/catalogs/m3/v1",
    theme_id: "neutral",
    summary: "三个部署方案对比",
    title: "部署方案",
    components: [
      { id: "root", component: "Column", props: { children: ["c1"] } },
      { id: "c1", component: "Card", props: { title: "方案 B", children: ["t1"] } },
      { id: "t1", component: "Text", props: { text: "延迟最低" } },
    ],
    data_model: {},
  },
});

describe("render_ui → ui_surface 块接线", () => {
  it("turns a tool_end payload into a ui_surface block", () => {
    let blocks = applyToolStart(undefined, { name: RENDER_UI_TOOL, input: {}, status: "running" });
    blocks = applyToolEnd(blocks, RENDER_UI_TOOL, SURFACE_OUTPUT);
    const surface = parseUiSurface(SURFACE_OUTPUT);
    expect(surface).not.toBeNull();
    expect(surface?.title).toBe("部署方案");
    blocks = appendUiSurfaceSnapshot(blocks, surface!);

    expect(blocks.map((block) => block.type)).toEqual(["tool", "ui_surface"]);
    // 有了界面块，就不再重复展示原始工具调用块
    expect(shouldRenderToolBlock(blocks, 0)).toBe(false);

    // 同一 surface 的第二批消息原地更新，而不是再刷一张卡片
    const updated = appendUiSurfaceSnapshot(blocks, { ...surface!, revision: 2 });
    expect(updated).toHaveLength(2);
    const surfaceBlock = updated[1];
    expect(surfaceBlock.type === "ui_surface" ? surfaceBlock.snapshot.revision : null).toBe(2);

    // 不同 surface 才新增卡片
    const twoSurfaces = appendUiSurfaceSnapshot(updated, {
      ...surface!,
      surfaceId: "other_plan",
      revision: 1,
    });
    expect(twoSurfaces).toHaveLength(3);
  });

  it("leaves the raw tool block visible when the payload is rejected", () => {
    let blocks = applyToolStart(undefined, { name: RENDER_UI_TOOL, input: {}, status: "running" });
    blocks = applyToolEnd(blocks, RENDER_UI_TOOL, JSON.stringify({ ok: false, errors: [] }));
    expect(parseUiSurface(JSON.stringify({ ok: false }))).toBeNull();
    expect(shouldRenderToolBlock(blocks, 0)).toBe(true);
  });

  it("renders the surface inside the message bubble instead of the tool call", () => {
    const surface = parseUiSurface(SURFACE_OUTPUT)!;
    const msg: Message = {
      role: "assistant",
      content: "",
      blocks: [
        { type: "tool", tool: { name: RENDER_UI_TOOL, input: {}, status: "done", output: SURFACE_OUTPUT } },
        { type: "ui_surface", snapshot: surface },
      ],
    };
    const html = renderToStaticMarkup(<MessageBubble msg={msg} />);
    expect(html).toContain("部署方案</h2>");
    expect(html).toContain("三个部署方案对比");
    expect(html).toContain("方案 B");
    expect(html).toContain("延迟最低");
    expect(html).not.toContain('data-tool-name="render_ui"');
  });
});

// 用 Vite 的 ?raw 读取本目录源码：既能做架构守卫，又不需要 Node 类型
const A2UI_SOURCES = import.meta.glob("./**/*.{ts,tsx}", {
  query: "?raw",
  import: "default",
  eager: true,
}) as Record<string, string>;

describe("L1 架构守卫", () => {
  it("a2ui 渲染层不引用 run/侧车提交通道（本地交互不触发新一轮）", () => {
    const entries = Object.entries(A2UI_SOURCES).filter(([path]) => !path.includes(".test."));
    // 守卫不能空跑：必须真的读到渲染层源码
    expect(entries.length).toBeGreaterThan(3);

    // 起 run 的通道：任何情况下都不允许出现在渲染层
    const offenders = entries
      .filter(([, source]) => /from "[^"]*chatRunClient"/.test(source))
      .map(([path]) => path);
    expect(offenders).toEqual([]);

    // REQ-114 起渲染层允许**只读取数**（/{a2ui}/resource），因此不能一刀切禁掉 lib/sidecar。
    // 但放行的边界要写死：只准 import 两个只读辅助，提交/授权/SSE 一律不准进。
    const ALLOWED_SIDECAR_IMPORTS = new Set(["resolveSidecarPort", "requestSidecarJson"]);
    const sidecarOffenders: string[] = [];
    for (const [path, source] of entries) {
      for (const match of source.matchAll(/import\s*\{([^}]*)\}\s*from\s*"[^"]*lib\/sidecar"/g)) {
        const names = match[1]!
          .split(",")
          .map((name) => name.trim().split(/\s+as\s+/)[0]!.trim())
          .filter(Boolean);
        const illegal = names.filter((name) => !ALLOWED_SIDECAR_IMPORTS.has(name));
        if (illegal.length) sidecarOffenders.push(`${path}: ${illegal.join(", ")}`);
      }
    }
    expect(sidecarOffenders).toEqual([]);

    // 直接发往会话运行端点的字符串也不该出现在渲染层
    const runPathOffenders = entries
      .filter(([, source]) => /["'`]\/chat(\/|\?|["'`])/.test(source) || /["'`]\/auth\//.test(source))
      .map(([path]) => path);
    expect(runPathOffenders).toEqual([]);
  });
});
