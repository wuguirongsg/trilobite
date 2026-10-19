// @vitest-environment jsdom

import { act } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { useI18n } from "../../i18n";
import { useThemeStore } from "../../stores/themeStore";
import { A2uiSurfaceCard } from "./A2uiSurface";
import { A2UI_COMPONENTS, A2UI_COMPONENT_NAMES } from "./catalog";
import { useSurfaceActionStore } from "./submit";
import type { A2uiSubmitRequest } from "./submit";
import { textRoleClass, toneText } from "./tokens";
import type { A2uiComponentDef, A2uiSurfaceSnapshot } from "./types";

// 本机 Node 26 不提供全局 localStorage（jsdom 环境同样没有），而 useThemeStore 会把主题
// 模式写进去；不装一个**有状态**的假存储，主题切换用例的断言会读到 undefined。
// 注意不能照抄空实现（getItem 恒返回 null）——那样断言照样失败，只是把错误藏起来。
vi.hoisted(() => {
  const store = new Map<string, string>();
  (globalThis as { localStorage?: Storage }).localStorage ??= {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => {
      store.set(key, String(value));
    },
    removeItem: (key: string) => {
      store.delete(key);
    },
    clear: () => {
      store.clear();
    },
    key: (index: number) => Array.from(store.keys())[index] ?? null,
    get length() {
      return store.size;
    },
  } as Storage;
});

// 必须早于模块导入：ChatMermaid 在导入期就读主题 store，进而调用 window.matchMedia
vi.hoisted(() => {
  if (typeof window !== "undefined" && typeof window.matchMedia !== "function") {
    Object.defineProperty(window, "matchMedia", {
      writable: true,
      value: (query: string) => ({
        matches: false,
        media: query,
        onchange: null,
        addEventListener: () => {},
        removeEventListener: () => {},
        addListener: () => {},
        removeListener: () => {},
        dispatchEvent: () => false,
      }),
    });
  }
});

beforeAll(() => {
  useI18n.setState({ locale: "zh-CN" });
});

function snapshot(
  components: A2uiComponentDef[],
  overrides: Partial<A2uiSurfaceSnapshot> = {},
): A2uiSurfaceSnapshot {
  return {
    surfaceId: "deploy_plan",
    revision: 3,
    themeId: "neutral",
    summary: "三个部署方案的成本与延迟对比",
    components,
    dataModel: { budget: 1200 },
    ...overrides,
  };
}

const richComponents: A2uiComponentDef[] = [
  { id: "root", component: "Column", props: { children: ["card", "tabs"], gap: "m" } },
  {
    id: "card",
    component: "Card",
    props: { title: "方案对比", variant: "outlined", children: ["t1", "d1", "f1", "b1"] },
  },
  { id: "t1", component: "Text", props: { text: "**要点**：延迟最低" } },
  { id: "d1", component: "Divider", props: {} },
  { id: "f1", component: "TextField", props: { label: "预算", value: { path: "/budget" }, inputType: "number" } },
  { id: "b1", component: "Button", props: { label: "选择方案 B", action: { name: "choose_plan" } } },
  { id: "tabs", component: "Tabs", props: { titles: ["概览", "明细"], children: ["tc1", "tc2"] } },
  { id: "tc1", component: "Text", props: { text: "概览内容" } },
  { id: "tc2", component: "Text", props: { text: "明细内容" } },
];

describe("A2uiSurfaceCard 渲染", () => {
  it("renders the visible title while keeping the full summary for assistive reading", () => {
    const html = renderToStaticMarkup(<A2uiSurfaceCard snapshot={snapshot(richComponents, { title: "部署方案" })} />);
    expect(html).toContain("三个部署方案的成本与延迟对比");
    expect(html).toContain("<h2");
    expect(html).toContain("部署方案</h2>");
    expect(html).toContain("sr-only");
    expect(html).toContain('data-a2ui-surface="deploy_plan"');
    expect(html).toContain('data-a2ui-revision="3"');
    expect(html).toContain('data-a2ui-theme="neutral"');
    // 面板根类名：REQ-113 起多一个 a2ui-enter（一次性进入动画），
    // 其余结构类名与动效改造前逐字相同——这条断言就是那件事的守卫。
    expect(html).toContain('class="a2ui-surface a2ui-enter flex w-full min-w-0 flex-col gap-2.5');
    expect(html).toContain('class="a2ui-surface-body flex w-full min-w-0 flex-col gap-2.5"');
    expect(html).toContain("方案对比");
    expect(html).toContain("<strong>要点</strong>");
    expect(html).toContain("预算");
    expect(html).toContain('value="1200"');
    expect(html).toContain("概览内容");
    expect(html).not.toContain("明细内容");
  });

  it("replays old snapshots without a title using a shortened visible fallback", () => {
    const longSummary = "这是旧快照的完整摘要，应该保留供辅助阅读，但不能全部抢占界面顶部，也不应该把所有新闻内容重新列在标题里。";
    const html = renderToStaticMarkup(<A2uiSurfaceCard snapshot={snapshot(richComponents, { summary: longSummary })} />);
    expect(html).toContain(longSummary);
    expect(html).toContain("sr-only");
    expect(html).toContain("<h2");
  });

  it("同一内容换主题只切换受控的色板和视觉配方", () => {
    for (const [themeId, profile] of [
      ["editorial", "editorial"],
      ["technical", "technical"],
      ["playful", "playful"],
      ["serious", "editorial"],
    ]) {
      const html = renderToStaticMarkup(<A2uiSurfaceCard snapshot={snapshot(richComponents, { themeId })} />);
      expect(html).toContain(`data-a2ui-theme="${themeId}"`);
      expect(html).toContain(`data-a2ui-style="${profile}"`);
      expect(html).toContain("方案对比");
      expect(html).toContain("延迟最低");
    }
  });

  it("does not repeat a model-generated headline that matches the surface title", () => {
    const html = renderToStaticMarkup(<A2uiSurfaceCard snapshot={snapshot([
      { id: "root", component: "Column", props: { children: ["title", "story"] } },
      { id: "title", component: "Text", props: { text: "今日要闻 · 2026年10月1日", variant: "headline" } },
      { id: "story", component: "Text", props: { text: "新闻正文" } },
    ], { title: "今日要闻 · 10月1日" })} />);
    expect(html.match(/今日要闻/g)).toHaveLength(1);
    expect(html).toContain("新闻正文");
  });

  it("keeps a distinct content headline below the surface title", () => {
    const html = renderToStaticMarkup(<A2uiSurfaceCard snapshot={snapshot([
      { id: "root", component: "Column", props: { children: ["story"] } },
      { id: "story", component: "Text", props: { text: "头条新闻", variant: "headline" } },
    ], { title: "今日要闻" })} />);
    expect(html).toContain("今日要闻</h2>");
    expect(html).toContain("头条新闻");
  });

  it("lets Text.variant control the actual Markdown text size", () => {
    const html = renderToStaticMarkup(
      <A2uiSurfaceCard snapshot={snapshot([
        { id: "root", component: "Column", props: { children: ["headline"] } },
        { id: "headline", component: "Text", props: { text: "重点新闻", variant: "headline" } },
      ])} />,
    );
    expect(html).toContain("text-xl font-medium");
    expect(html).toContain("agent-md text-sm a2ui-md");
  });

  it("keeps action buttons visible but disabled when the host has not wired a submit channel", () => {
    const html = renderToStaticMarkup(<A2uiSurfaceCard snapshot={snapshot(richComponents)} />);
    expect(html).toContain("选择方案 B");
    expect(html).toContain("disabled");
    // 禁用必须给出原因，而不是静默变灰
    expect(html).toContain("预览模式");
  });

  it("degrades unknown components into a visible placeholder instead of blanking", () => {
    const html = renderToStaticMarkup(
      <A2uiSurfaceCard
        snapshot={snapshot([
          { id: "root", component: "Column", props: { children: ["weird"] } },
          { id: "weird", component: "Hologram", props: {} },
        ])}
      />,
    );
    expect(html).toContain("此界面包含当前版本不支持的元素");
    expect(html).toContain("Hologram");
    expect(html).toContain("已降级渲染");
  });

  it("explains when the tree has no root", () => {
    const html = renderToStaticMarkup(
      <A2uiSurfaceCard snapshot={snapshot([{ id: "a", component: "Text", props: { text: "孤立" } }])} />,
    );
    expect(html).toContain("界面数据不完整");
  });

  it("reports dangling references in the collapsed degradation note", () => {
    const html = renderToStaticMarkup(
      <A2uiSurfaceCard
        snapshot={snapshot([
          { id: "root", component: "Column", props: { children: ["ghost"] } },
        ])}
      />,
    );
    expect(html).toContain("已降级渲染");
    expect(html).toContain("unknown-ref");
  });

  it("rejects unsafe image sources but accepts http(s) and relative ones", () => {
    const unsafe = renderToStaticMarkup(
      <A2uiSurfaceCard
        snapshot={snapshot([
          { id: "root", component: "Column", props: { children: ["img"] } },
          { id: "img", component: "Image", props: { src: "javascript:alert(1)", alt: "x" } },
        ])}
      />,
    );
    expect(unsafe).toContain("不支持的图片来源");
    expect(unsafe).not.toContain("javascript:alert(1)");

    const safe = renderToStaticMarkup(
      <A2uiSurfaceCard
        snapshot={snapshot([
          { id: "root", component: "Column", props: { children: ["img"] } },
          { id: "img", component: "Image", props: { src: "https://example.com/a.png", alt: "图" } },
        ])}
      />,
    );
    expect(safe).toContain('src="https://example.com/a.png"');
  });
});

describe("A2uiSurfaceCard 本地交互（L1）", () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    (globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean })
      .IS_REACT_ACT_ENVIRONMENT = true;
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
    act(() => {
      root.render(<A2uiSurfaceCard snapshot={snapshot(richComponents)} />);
    });
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  it("switches existing surfaces between content and app themes", () => {
    const setMode = useThemeStore.getState().setA2uiThemeMode;
    try {
      act(() => {
        setMode("content");
        root.render(<A2uiSurfaceCard snapshot={snapshot(richComponents, { themeId: "editorial" })} />);
      });
      expect(container.querySelector("[data-a2ui-surface]")?.getAttribute("data-a2ui-theme")).toBe("editorial");
      act(() => setMode("app"));
      expect(localStorage.getItem("tlb:a2ui-theme-mode")).toBe("app");
      expect(container.querySelector("[data-a2ui-surface]")?.getAttribute("data-a2ui-theme")).toBe("app");
    } finally {
      act(() => setMode("content"));
    }
  });

  it("switches tabs locally without leaving the component", () => {
    expect(container.textContent).toContain("概览内容");
    const tabs = Array.from(container.querySelectorAll('[role="tab"]'));
    expect(tabs).toHaveLength(2);
    act(() => {
      (tabs[1] as HTMLButtonElement).dispatchEvent(new MouseEvent("mousedown", { bubbles: true, button: 0 }));
    });
    expect(container.textContent).toContain("明细内容");
    expect(container.textContent).not.toContain("概览内容");
  });

  it("keeps typed input in local state only", () => {
    const input = container.querySelector("input") as HTMLInputElement;
    expect(input.value).toBe("1200");
    const setter = Object.getOwnPropertyDescriptor(
      window.HTMLInputElement.prototype,
      "value",
    )?.set;
    act(() => {
      setter?.call(input, "900");
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    expect((container.querySelector("input") as HTMLInputElement).value).toBe("900");
  });
});

describe("前端组件目录", () => {
  // 必须与 sidecar `tlb_agent/a2ui/catalog.py` 的 COMPONENTS 保持一致（加/删组件要同时改两处）。
  it("matches the sidecar catalog whitelist", () => {
    expect(A2UI_COMPONENT_NAMES.slice().sort()).toEqual(
      [
        "Avatar",
        "Button",
        "Card",
        "Chip",
        "ChoiceGroup",
        "Column",
        "DataTable",
        "Divider",
        "EntityItem",
        "Form",
        "Icon",
        "Image",
        "Link",
        "List",
        "NewsItem",
        "Progress",
        "Row",
        "Section",
        "Stat",
        "Tabs",
        "Text",
        "TextField",
      ],
    );
    for (const name of A2UI_COMPONENT_NAMES) {
      expect(typeof A2UI_COMPONENTS[name]).toBe("function");
    }
  });
});

describe("新闻条目", () => {
  it("分别呈现标题、摘要、来源、时间、原文链接和真实配图，并区分栏目", () => {
    const html = renderToStaticMarkup(
      <A2uiSurfaceCard
        snapshot={snapshot([
          { id: "root", component: "Column", props: { children: ["lead", "sec"] } },
          {
            id: "lead", component: "NewsItem", props: {
              headline: "今日头条", summary: "有上下文的一句话摘要。", source: "示例媒体",
              url: "https://example.com/story", time: "10:30", category: "国际",
              imageUrl: "https://example.com/cover.jpg", imageAlt: "现场照片", prominence: "lead",
            },
          },
          { id: "sec", component: "Section", props: { title: "科技与 AI", variant: "editorial", children: ["list"] } },
          { id: "list", component: "List", props: { children: ["other"], density: "compact" } },
          {
            id: "other", component: "NewsItem", props: {
              headline: "另一则新闻", summary: "第二则的正文摘要。", source: "另一媒体",
              url: "https://example.org/other", category: "科技",
            },
          },
        ])}
      />,
    );
    expect(html).toContain("a2ui-news-lead");
    expect(html).toContain("a2ui-news-row");
    expect(html).toContain("今日头条");
    expect(html).toContain("有上下文的一句话摘要。");
    expect(html).toContain("示例媒体");
    expect(html).toContain("10:30");
    expect(html).toContain('href="https://example.com/story"');
    expect(html).toContain('src="https://example.com/cover.jpg"');
    expect(html).toContain('alt="现场照片"');
    expect(html).toContain("阅读原文");
    expect(html).toContain("border-t-2");
    expect(html).toContain("a2ui-editorial-section");
    expect(html).toContain("时间未标注");
  });

  it("把可解析的原文时间显示为可读日期并保留原始时间语义", () => {
    const html = renderToStaticMarkup(
      <A2uiSurfaceCard snapshot={snapshot([
        { id: "root", component: "Column", props: { children: ["dated", "published"] } },
        { id: "dated", component: "NewsItem", props: {
          headline: "日期新闻", summary: "摘要。", source: "示例媒体",
          url: "https://example.com/dated", time: "2026-10-01",
        } },
        { id: "published", component: "NewsItem", props: {
          headline: "带时间新闻", summary: "摘要。", source: "示例媒体",
          url: "https://example.com/published", time: "2026-10-01T10:23:00Z",
        } },
      ])} />,
    );
    expect(html).toContain('dateTime="2026-10-01"');
    expect(html).toContain("2026年10月1日");
    expect(html).toContain('dateTime="2026-10-01T10:23:00Z"');
    expect(html).not.toContain(">2026-10-01T10:23:00Z</time>");
  });
});



describe("契约与渲染器一致性（实机回归）", () => {
  it("Text.variant 真的改变排版，List 不再渲染浏览器默认圆点与缩进", () => {
    const html = renderToStaticMarkup(
      <A2uiSurfaceCard
        snapshot={snapshot([
          { id: "root", component: "Column", props: { children: ["h", "l"] } },
          { id: "h", component: "Text", props: { text: "今日要闻", variant: "headline" } },
          { id: "l", component: "List", props: { children: ["i1", "i2"], density: "compact" } },
          { id: "i1", component: "Text", props: { text: "第一条" } },
          { id: "i2", component: "Text", props: { text: "第二条", variant: "label" } },
        ])}
      />,
    );
    // 模型写了 headline / label，就必须真的渲染成对应排版，不能都按 body 输出
    expect(html).toContain(textRoleClass("headline"));
    expect(html).toContain(textRoleClass("label"));
    // preflight 关闭时 ul 会带浏览器默认圆点与 40px 缩进，必须被重置
    expect(html).toContain("list-none");
    expect(html).toContain("p-0");
  });
});



describe("表现力包（Chip / Stat / Section）", () => {
  it("tone 落到色角色；Chip 是胶囊、Stat 数值带语义色、Section 标题已清默认外边距", () => {
    const html = renderToStaticMarkup(
      <A2uiSurfaceCard
        snapshot={snapshot([
          { id: "root", component: "Column", props: { children: ["sec"] } },
          {
            id: "sec",
            component: "Section",
            props: { title: "今日要闻", subtitle: "共 10 条", children: ["chip", "stat"] },
          },
          { id: "chip", component: "Chip", props: { label: "AI 监管", icon: "shield", tone: "primary" } },
          { id: "stat", component: "Stat", props: { value: "10", label: "条", hint: "24 小时内", tone: "primary" } },
        ])}
      />,
    );
    // Chip 的颜色由 recipes.css 的 `[data-a2ui-tone]` 规则给出，渲染期真正的契约是**这个属性**；
    // 挂在 className 上的那份色角色类此前完全被 CSS 覆盖，是死代码，R3-2 已删（同一份断言当时靠它才通过）。
    expect(html).toContain('data-a2ui-tone="primary"');
    expect(html).toContain("rounded-full");
    // Stat 的数值仍走色角色（主题包下 `text-primary` 解析到 `--ink-primary`）
    expect(html).toContain(toneText("primary"));
    // R3-2：数值等宽；hint 带标记（字重由 recipes.css 落，不在 className 里拼同层字重类）
    expect(html).toContain("tabular-nums");
    expect(html).toContain("data-a2ui-stat-hint");
    expect(html).toContain("m-0 ");
    expect(html).toContain("今日要闻");
    expect(html).toContain("AI 监管");
  });
});



describe("数据展示组件（Progress / DataTable）", () => {
  it("进度用色角色而不是写死色号，表格数字列右对齐、表头已清浏览器默认居中", () => {
    const html = renderToStaticMarkup(
      <A2uiSurfaceCard
        snapshot={snapshot([
          { id: "root", component: "Column", props: { children: ["p1", "p2", "table"] } },
          { id: "p1", component: "Progress", props: { value: 42, label: "核对进度" } },
          { id: "p2", component: "Progress", props: { variant: "circular", tone: "tertiary" } },
          {
            id: "table",
            component: "DataTable",
            props: {
              columns: ["来源", "条数"],
              rows: [
                ["The Verge", "3"],
                ["BBC", "12"],
              ],
              caption: "来源分布",
            },
          },
        ])}
      />,
    );
    expect(html).toContain(toneText("primary")); // 默认进度色 = primary
    expect(html).toContain(toneText("tertiary")); // 圆环跟随 tone
    expect(html).toContain("bg-current"); // 填充色继承 tone，不写死色号
    expect(html).toContain("stroke-current");
    expect(html).toContain("42%");
    expect(html).toContain("text-right"); // 整列是数字 → 右对齐
    expect(html).toContain("text-left"); // 文本列保持左对齐
    expect(html).toContain("border-collapse"); // preflight 关闭：表格必须显式重置
    expect(html).toContain("tabular-nums"); // R3-1：数值列等宽数字（Tailwind 工具类 + base 层 --tw-* 默认值）
    expect(html).toContain("hover:bg-surface-container"); // R3-1：行 hover（实色令牌）
    expect(html).toContain("min-w-[32rem]"); // R3-1：窄屏不压扁列宽，改为容器内横向滚动
    expect(html).toContain("来源分布");
    expect(html).not.toContain("null%"); // 不确定进度不得渲染出 "null%"
  });

  it("行内容比列数少时不崩：缺的列留空", () => {
    const html = renderToStaticMarkup(
      <A2uiSurfaceCard
        snapshot={snapshot([
          { id: "root", component: "Column", props: { children: ["table"] } },
          { id: "table", component: "DataTable", props: { columns: ["A", "B"], rows: [["1"]] } },
        ])}
      />,
    );
    expect(html).toContain("A");
    expect(html).toContain("1");
  });
});



describe("实体条目形态（EntityItem / Link / Image 尺寸）", () => {
  it("实体条目渲染缩略图、属性行、来源与链接位，链接是 <a> 而不是裸露地址", () => {
    const html = renderToStaticMarkup(
      <A2uiSurfaceCard
        snapshot={snapshot([
          { id: "root", component: "Column", props: { children: ["sku"] } },
          {
            id: "sku",
            component: "EntityItem",
            props: {
              title: "狗狗四季雨靴 · 中大型犬",
              subtitle: "防水 + 软底 + 防掉",
              image: "https://example.com/shoe.jpg",
              imageAlt: "商品主图",
              attributes: [["价格", "需登录查看"], ["起订量", "2 双"]],
              source: "1688 供应商 A",
              prominence: "lead",
              children: ["detail"],
            },
          },
          {
            id: "detail",
            component: "Link",
            props: { label: "查看详情", href: "https://detail.1688.com/offer/1.html" },
          },
        ])}
      />,
    );
    expect(html).toContain("a2ui-entity");
    expect(html).toContain("a2ui-entity-has-image");
    expect(html).toContain("狗狗四季雨靴");
    expect(html).toContain("a2ui-entity-attr-label");
    expect(html).toContain("需登录查看");
    expect(html).toContain("1688 供应商 A");
    expect(html).toContain('href="https://detail.1688.com/offer/1.html"');
    expect(html).toContain('rel="noopener noreferrer"');
    expect(html).toContain("查看详情");
  });

  it("Link 地址不合法时降级为文字，不画成可点外链", () => {
    const html = renderToStaticMarkup(
      <A2uiSurfaceCard
        snapshot={snapshot([
          { id: "root", component: "Column", props: { children: ["go"] } },
          { id: "go", component: "Link", props: { label: "查看详情", href: "javascript:alert(1)" } },
        ])}
      />,
    );
    expect(html).toContain("查看详情");
    expect(html).not.toContain("href=");
    expect(html).not.toContain("javascript:alert(1)");
  });

  it("Image 给了比例就固定形状并裁切填满，给了占宽档就收敛尺寸", () => {
    const html = renderToStaticMarkup(
      <A2uiSurfaceCard
        snapshot={snapshot([
          { id: "root", component: "Column", props: { children: ["pic"] } },
          {
            id: "pic",
            component: "Image",
            props: { src: "https://example.com/a.jpg", alt: "图", ratio: "1:1", size: "s" },
          },
        ])}
      />,
    );
    expect(html).toContain("aspect-square");
    expect(html).toContain("object-cover");
    expect(html).toContain("max-w-[96px]");
  });
});


describe("布局钩子：组件必须带语义类名", () => {
  it("Row 渲染出 a2ui-row —— 实体网格的列数与等宽全靠它选中", () => {
    // 这条守卫是补出来的：2026-10-02 做实体网格时，A2uiRow 只输出 Tailwind 工具类，
    // 样式里的 .a2ui-row 规则从未匹配，网格静默失效（宽度还是 701/517/304/320）。
    const html = renderToStaticMarkup(
      <A2uiSurfaceCard
        snapshot={snapshot([
          { id: "root", component: "Row", props: { children: ["a"], gap: "m", wrap: true } },
          { id: "a", component: "Text", props: { text: "内容", variant: "body" } },
        ])}
      />,
    );
    expect(html).toContain("a2ui-row");
  });
});



describe("L2 提交型交互（按钮 → 宿主）", () => {
  let container: HTMLDivElement;
  let root: Root;

  const submitComponents: A2uiComponentDef[] = [
    { id: "root", component: "Column", props: { children: ["b1"] } },
    {
      id: "b1",
      component: "Button",
      props: { label: "确认 B", action: { name: "choose_plan", context: { plan: "B" } } },
    },
  ];

  beforeEach(() => {
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    useSurfaceActionStore.setState({ submit: null, latestRevisions: {}, submittedKeys: new Set() });
  });

  it("没有接提交通道时按钮保持禁用（预览模式不该看起来能点）", () => {
    const html = renderToStaticMarkup(<A2uiSurfaceCard snapshot={snapshot(submitComponents)} />);
    expect(html).toContain("disabled");
    expect(html).toContain("预览模式");
  });

  it("点击提交把结构化请求交给宿主：surface / 修订 / 组件 / 动作 / 字段都取自契约", async () => {
    const seen: A2uiSubmitRequest[] = [];
    useSurfaceActionStore.setState({
      submit: (request) => {
        seen.push(request);
      },
    });

    await act(async () => {
      root.render(<A2uiSurfaceCard snapshot={snapshot(submitComponents)} />);
    });
    const button = container.querySelector<HTMLButtonElement>("button.a2ui-button");
    expect(button?.disabled).toBe(false);

    await act(async () => {
      button?.click();
    });

    expect(seen).toHaveLength(1);
    expect(seen[0]).toMatchObject({
      surfaceId: "deploy_plan",
      componentId: "b1",
      revision: 3,
      actionName: "choose_plan",
      context: { plan: "B" },
    });
  });

  it("本对话里该 surface 已有更新修订时，旧卡片的按钮自动变灰", async () => {
    useSurfaceActionStore.setState({ submit: () => {}, latestRevisions: { deploy_plan: 4 } });

    await act(async () => {
      root.render(<A2uiSurfaceCard snapshot={snapshot(submitComponents)} />);
    });
    const button = container.querySelector<HTMLButtonElement>("button.a2ui-button");
    expect(button?.disabled).toBe(true);
    expect(button?.getAttribute("title")).toContain("界面已更新");
  });

  it("已提交过的按钮保持禁用：不依赖模型是否重画界面", async () => {
    useSurfaceActionStore.setState({
      submit: () => {},
      latestRevisions: {},
      submittedKeys: new Set(["deploy_plan:b1:3:choose_plan"]),
    });

    await act(async () => {
      root.render(<A2uiSurfaceCard snapshot={snapshot(submitComponents)} />);
    });
    const button = container.querySelector<HTMLButtonElement>("button.a2ui-button");
    expect(button?.disabled).toBe(true);
    expect(button?.getAttribute("title")).toContain("已提交");
  });
});



describe("L2 选择组（ChoiceGroup → 宿主）", () => {
  let container: HTMLDivElement;
  let root: Root;

  const singleComponents: A2uiComponentDef[] = [
    { id: "root", component: "Column", props: { children: ["cg"] } },
    {
      id: "cg",
      component: "ChoiceGroup",
      props: {
        label: "接下来做什么？",
        options: ["先改提示词", "补选择组组件"],
        mode: "single",
        action: { name: "choose_next", context: { from: "plan_review" } },
      },
    },
  ];

  const multiComponents: A2uiComponentDef[] = [
    { id: "root", component: "Column", props: { children: ["cg"] } },
    {
      id: "cg",
      component: "ChoiceGroup",
      props: {
        options: ["甲", "乙", "丙"],
        mode: "multi",
        confirmLabel: "就选这些",
        action: { name: "pick_many" },
      },
    },
  ];

  beforeEach(() => {
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    useSurfaceActionStore.setState({ submit: null, latestRevisions: {}, submittedKeys: new Set() });
  });

  it("单选渲染成 radiogroup + role=radio，并带出 label 与选项", () => {
    const html = renderToStaticMarkup(<A2uiSurfaceCard snapshot={snapshot(singleComponents)} />);
    expect(html).toContain('role="radiogroup"');
    expect(html).toContain('role="radio"');
    expect(html).toContain("接下来做什么？");
    expect(html).toContain("先改提示词");
    expect(html).toContain("a2ui-choice-option");
  });

  it("矩阵选项保留原提交值，并展示受限的副题、指标与键位", async () => {
    const seen: A2uiSubmitRequest[] = [];
    useSurfaceActionStore.setState({ submit: (request) => void seen.push(request) });
    const rich = singleComponents.map((item) => item.id === "cg" ? {
      ...item,
      props: { ...item.props, variant: "matrix", selected: "先改提示词", descriptions: ["快速执行", "仔细核查"], metrics: [["1.2ms", "高吞吐"], ["4.8ms", "低功耗"]] },
    } : item);
    await act(async () => root.render(<A2uiSurfaceCard snapshot={snapshot(rich)} />));
    expect(container.querySelector('[data-a2ui-variant="matrix"]')?.textContent).toContain("快速执行");
    expect(container.querySelector('[data-a2ui-variant="matrix"]')?.textContent).toContain("1.2ms");
    expect(container.querySelectorAll(".a2ui-choice-key")).toHaveLength(2);
    expect(container.querySelectorAll<HTMLButtonElement>("button.a2ui-choice-option")[0]?.getAttribute("aria-checked")).toBe("true");
    // 默认要显式确认：选另一项只改选中态，点了确认才提交
    await act(async () => container.querySelectorAll<HTMLButtonElement>("button.a2ui-choice-option")[1]?.click());
    expect(seen).toHaveLength(0);
    await act(async () => container.querySelector<HTMLButtonElement>("button.a2ui-choice-confirm")?.click());
    expect(seen[0]?.context?.selected).toBe("补选择组组件");
  });

  it("没有接提交通道时选项与确认按钮都禁用（预览模式不该看起来能点）", () => {
    const html = renderToStaticMarkup(<A2uiSurfaceCard snapshot={snapshot(singleComponents)} />);
    expect(html).toContain("disabled");
  });

  it("单选默认：点某一项只选中，点确认才提交（REQ-104）", async () => {
    const seen: A2uiSubmitRequest[] = [];
    useSurfaceActionStore.setState({ submit: (r) => void seen.push(r) });

    await act(async () => {
      root.render(<A2uiSurfaceCard snapshot={snapshot(singleComponents)} />);
    });
    const option = container.querySelector<HTMLButtonElement>("button.a2ui-choice-option");
    expect(option?.disabled).toBe(false);
    expect(option?.textContent).toContain("先改提示词");
    // 未选任何项时确认按钮禁用，避免提交空选择
    expect(container.querySelector<HTMLButtonElement>("button.a2ui-choice-confirm")?.disabled).toBe(true);

    await act(async () => {
      option?.click();
    });
    expect(seen).toHaveLength(0);

    await act(async () => {
      container.querySelector<HTMLButtonElement>("button.a2ui-choice-confirm")?.click();
    });
    expect(seen).toHaveLength(1);
    expect(seen[0]).toMatchObject({
      surfaceId: "deploy_plan",
      componentId: "cg",
      revision: 3,
      actionName: "choose_next",
      context: { from: "plan_review", selected: "先改提示词" },
    });
  });

  it("submit=instant 保留旧行为：点某一项即提交、不渲染确认按钮", async () => {
    const seen: A2uiSubmitRequest[] = [];
    useSurfaceActionStore.setState({ submit: (r) => void seen.push(r) });
    const instant = singleComponents.map((item) => item.id === "cg"
      ? { ...item, props: { ...item.props, submit: "instant" } }
      : item);

    await act(async () => {
      root.render(<A2uiSurfaceCard snapshot={snapshot(instant)} />);
    });
    expect(container.querySelector('[data-a2ui-submit="instant"]')).not.toBeNull();
    expect(container.querySelector<HTMLButtonElement>("button.a2ui-choice-confirm")).toBeNull();

    await act(async () => {
      container.querySelector<HTMLButtonElement>("button.a2ui-choice-option")?.click();
    });
    expect(seen).toHaveLength(1);
    expect(seen[0]?.context?.selected).toBe("先改提示词");
  });

  it("多选勾选若干项后点确认才提交：selected 是选中文本数组", async () => {
    const seen: A2uiSubmitRequest[] = [];
    useSurfaceActionStore.setState({ submit: (r) => void seen.push(r) });

    await act(async () => {
      root.render(<A2uiSurfaceCard snapshot={snapshot(multiComponents)} />);
    });
    const options = Array.from(container.querySelectorAll<HTMLButtonElement>("button.a2ui-choice-option"));
    expect(options).toHaveLength(3);
    // 未勾选任何项时确认按钮禁用，避免提交空选择
    expect(container.querySelector<HTMLButtonElement>("button.a2ui-choice-confirm")?.disabled).toBe(true);

    await act(async () => {
      options[0]?.click();
      options[2]?.click();
    });
    expect(container.querySelector<HTMLButtonElement>("button.a2ui-choice-confirm")?.disabled).toBe(false);

    await act(async () => {
      container.querySelector<HTMLButtonElement>("button.a2ui-choice-confirm")?.click();
    });

    expect(seen).toHaveLength(1);
    expect(seen[0]?.context).toEqual({ selected: ["甲", "丙"] });
    expect(container.textContent).toContain("就选这些");
  });

  it("已提交过的选择组保持禁用：不依赖模型是否重画界面", async () => {
    useSurfaceActionStore.setState({
      submit: () => {},
      latestRevisions: {},
      submittedKeys: new Set(["deploy_plan:cg:3:choose_next"]),
    });

    await act(async () => {
      root.render(<A2uiSurfaceCard snapshot={snapshot(singleComponents)} />);
    });
    const option = container.querySelector<HTMLButtonElement>("button.a2ui-choice-option");
    expect(option?.disabled).toBe(true);
    expect(option?.getAttribute("title")).toContain("已提交");
  });
});

describe("Form 表单容器（一屏多问一次提交，REQ-105）", () => {
  let container: HTMLDivElement;
  let root: Root;

  const formComponents: A2uiComponentDef[] = [
    { id: "root", component: "Column", props: { children: ["form"] } },
    {
      id: "form",
      component: "Form",
      props: {
        confirmLabel: "提交这两个决定",
        action: { name: "choose_decisions" },
        children: ["q1", "box"],
      },
    },
    {
      id: "q1",
      component: "ChoiceGroup",
      props: {
        label: "下单到哪一步？",
        name: "order_boundary",
        options: ["备到提交前，付款我按", "可以点下单，付款我按"],
        mode: "single",
      },
    },
    // 字段允许放在排版容器里：靠 React Context 注册，不必是 Form 的直接子节点
    { id: "box", component: "Column", props: { children: ["q2"] } },
    {
      id: "q2",
      component: "ChoiceGroup",
      props: {
        label: "多标签是硬需求吗？",
        name: "tabs",
        options: ["三个后台同时开着", "能来回切、会话不丢即可"],
        mode: "single",
      },
    },
  ];

  beforeEach(() => {
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    useSurfaceActionStore.setState({ submit: null, latestRevisions: {}, submittedKeys: new Set() });
  });

  it("字段不各自提交：表单内不出现选择组自己的确认按钮", async () => {
    useSurfaceActionStore.setState({ submit: () => {} });
    await act(async () => root.render(<A2uiSurfaceCard snapshot={snapshot(formComponents)} />));
    expect(container.querySelectorAll("button.a2ui-choice-confirm")).toHaveLength(0);
    expect(container.querySelectorAll("button.a2ui-form-confirm")).toHaveLength(1);
    // 一个答案都没有时不给提交（空表单提交等于什么都没说）
    expect(container.querySelector<HTMLButtonElement>("button.a2ui-form-confirm")?.disabled).toBe(true);
  });

  it("两个问题只提交一次：context 是扁平字段名，不带 selected", async () => {
    const seen: A2uiSubmitRequest[] = [];
    useSurfaceActionStore.setState({ submit: (r) => void seen.push(r) });
    await act(async () => root.render(<A2uiSurfaceCard snapshot={snapshot(formComponents)} />));

    const options = Array.from(container.querySelectorAll<HTMLButtonElement>("button.a2ui-choice-option"));
    expect(options).toHaveLength(4);
    await act(async () => {
      options[0]?.click();
    });
    expect(container.textContent).toContain("已答 1/2");
    await act(async () => {
      options[2]?.click();
    });
    // 勾完两问仍未提交，只是进度可见
    expect(seen).toHaveLength(0);

    await act(async () => {
      container.querySelector<HTMLButtonElement>("button.a2ui-form-confirm")?.click();
    });
    expect(seen).toHaveLength(1);
    expect(seen[0]).toMatchObject({
      surfaceId: "deploy_plan",
      componentId: "form",
      revision: 3,
      actionName: "choose_decisions",
      context: { order_boundary: "备到提交前，付款我按", tabs: "三个后台同时开着" },
    });
    expect(seen[0]?.context).not.toHaveProperty("selected");
  });

  it("未答的问题不进 context：只答一问也能提交（模型看得到缺了哪个键）", async () => {
    const seen: A2uiSubmitRequest[] = [];
    useSurfaceActionStore.setState({ submit: (r) => void seen.push(r) });
    await act(async () => root.render(<A2uiSurfaceCard snapshot={snapshot(formComponents)} />));

    await act(async () => {
      container.querySelectorAll<HTMLButtonElement>("button.a2ui-choice-option")[2]?.click();
    });
    await act(async () => {
      container.querySelector<HTMLButtonElement>("button.a2ui-form-confirm")?.click();
    });

    expect(seen).toHaveLength(1);
    expect(seen[0]?.context).toEqual({ tabs: "三个后台同时开着" });
  });

  it("已提交过的表单保持禁用并写明原因（字段随之不可点）", async () => {
    useSurfaceActionStore.setState({
      submit: () => {},
      latestRevisions: {},
      submittedKeys: new Set(["deploy_plan:form:3:choose_decisions"]),
    });
    await act(async () => root.render(<A2uiSurfaceCard snapshot={snapshot(formComponents)} />));
    const button = container.querySelector<HTMLButtonElement>("button.a2ui-form-confirm");
    expect(button?.disabled).toBe(true);
    expect(button?.textContent).toContain("已提交");
    expect(container.querySelector<HTMLButtonElement>("button.a2ui-choice-option")?.disabled).toBe(true);
  });
});

describe("R3-3 / R3-4 形制切片（Button 状态 / TextField / 排列标记）", () => {
  let container: HTMLDivElement;
  let root: Root;

  const formComponents: A2uiComponentDef[] = [
    { id: "root", component: "Column", props: { children: ["card"] } },
    {
      id: "card",
      component: "Card",
      props: { title: "提交", variant: "outlined", children: ["b1", "b2", "f1", "cg"] },
    },
    { id: "b1", component: "Button", props: { label: "确认提交", variant: "primary", action: { name: "go" } } },
    { id: "b2", component: "Button", props: { label: "查看详情", variant: "outline", action: { name: "detail" } } },
    { id: "f1", component: "TextField", props: { label: "负责人", required: true } },
    {
      id: "cg",
      component: "ChoiceGroup",
      props: { options: ["甲", "乙", "丙"], action: { name: "pick" } },
    },
  ];

  beforeEach(() => {
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    useSurfaceActionStore.setState({ submit: null, latestRevisions: {}, submittedKeys: new Set() });
  });

  it("根因标记就位：surface 带 border-style 范围、按钮带 variant、选择组带填充标记", () => {
    const html = renderToStaticMarkup(<A2uiSurfaceCard snapshot={snapshot(formComponents)} />);
    // border-style 此前无人提供，描边整条不渲染（见 formFlags.ts 的 borders 注释）
    expect(html).toContain('data-a2ui-borders="on"');
    // 状态层要按 variant 命中 recipes.css 的 color-mix 规则
    expect(html).toContain('data-a2ui-button-form="r3"');
    // 排版度量（字号阶/行高/字距/间距）只在带该标记时生效
    expect(html).toContain('data-a2ui-typography="on"');
    // 默认画布用宿主提供的网格底纹；技术档不再渲染旧蓝紫 SVG。
    expect(html).toContain('data-a2ui-decor="on"');
    expect(html).not.toContain('a2ui-stage-art');
    expect(html).toContain('data-a2ui-art=');
    // 舞台必须复制主题属性，否则取不到主题包的色角色（变量只向下继承）；
    // 这里 fixture 的 themeId 是 neutral，断言两者一致即可。
    expect(html).toMatch(/a2ui-stage[^>]*data-a2ui-theme="neutral"/);
    expect(html).toContain('data-a2ui-button-variant="outline"');
    expect(html).toContain('data-a2ui-choice-fill="on"');
  });

  it("契约里的 required 落到 DOM，而不只是画一个星号", async () => {
    await act(async () => {
      useSurfaceActionStore.setState({ submit: () => {} });
      root.render(<A2uiSurfaceCard snapshot={snapshot(formComponents)} />);
    });
    const input = container.querySelector<HTMLInputElement>("input.a2ui-field");
    expect(input?.required).toBe(true);
  });

  it("待提交与禁用不再同形：进度环 + 状态文字 + aria-busy，结束后回到 idle", async () => {
    let release: () => void = () => {};
    await act(async () => {
      useSurfaceActionStore.setState({
        submit: () =>
          new Promise<void>((resolve) => {
            release = resolve;
          }),
      });
      root.render(<A2uiSurfaceCard snapshot={snapshot(formComponents)} />);
    });
    const button = container.querySelector<HTMLButtonElement>("button.a2ui-button");
    expect(button?.getAttribute("data-a2ui-button-state")).toBe("idle");

    await act(async () => {
      button?.click();
    });
    expect(button?.getAttribute("data-a2ui-button-state")).toBe("pending");
    expect(button?.getAttribute("aria-busy")).toBe("true");
    expect(button?.querySelector(".a2ui-button-spinner")).not.toBeNull();
    expect(button?.textContent).toContain("提交中…");

    await act(async () => {
      release();
    });
    expect(button?.getAttribute("data-a2ui-button-state")).toBe("idle");
    expect(button?.getAttribute("aria-busy")).toBeNull();
  });
});
