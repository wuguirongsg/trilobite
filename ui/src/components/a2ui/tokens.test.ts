import { describe, expect, it } from "vitest";
import {
  CARD_VARIANT,
  DEFAULT_CARD_VARIANT,
  DURATION,
  EASING,
  ELEVATION,
  EMPHASIZED,
  ENTER,
  FOCUS_RING,
  OVERLINE,
  POP,
  SHAPE,
  SPRING_IN,
  TEXT,
  motion,
  textRoleClass,
  toneName,
  toneSurface,
  toneText,
} from "./tokens";

const ROLES = ["display", "headline", "title", "body", "label"] as const;
const SCALES = ["s", "m", "l"] as const;

describe("A2UI 设计令牌", () => {
  it("每个排版角色都有 s/m/l 三档，且没有两个角色塌成同一观感", () => {
    const seen = new Set<string>();
    for (const role of ROLES) {
      for (const scale of SCALES) {
        const value = TEXT[role][scale];
        expect(value, `${role}.${scale} 缺失`).toBeTruthy();
        expect(seen.has(value), `${role}.${scale} 与既有令牌重复：${value}`).toBe(false);
        seen.add(value);
      }
    }
  });

  it("标题不得等于正文（实机踩过：卡片标题比正文还小，整块看起来是平的）", () => {
    expect(TEXT.title.m).not.toBe(TEXT.body.m);
    expect(TEXT.title.m).toContain("font-medium");
  });

  it("形状与高度是闭集，避免组件各写各的圆角", () => {
    expect(Object.keys(SHAPE).sort()).toEqual(["full", "l", "m", "none", "s", "xl", "xs"]);
    expect(ELEVATION).toHaveLength(4);
  });

  it("上标样式与应用既有设计语言一致", () => {
    expect(OVERLINE).toContain("uppercase");
    expect(OVERLINE).toContain("tracking-widest");
  });
});

describe("契约与渲染器的一致性", () => {
  it("Text.variant 的四个取值必须渲染成四种不同排版", () => {
    const classes = ["body", "title", "headline", "label"].map((value) => textRoleClass(value));
    expect(new Set(classes).size).toBe(4);
    expect(textRoleClass("headline")).toBe(TEXT.headline.m);
    expect(textRoleClass("title")).toBe(TEXT.title.m);
    expect(textRoleClass("label")).toBe(TEXT.label.m);
  });

  it("未知 variant 回落到 body，而不是退化成无样式文本", () => {
    expect(textRoleClass("caption")).toBe(TEXT.body.m);
    expect(textRoleClass(undefined)).toBe(TEXT.body.m);
  });

  it("描边卡必须用 outline 角色：白色面板上 outline-variant 太浅，卡片边界会消失", () => {
    expect(DEFAULT_CARD_VARIANT).toBe("outlined");
    expect(CARD_VARIANT.outlined).toContain("border-outline");
    expect(CARD_VARIANT.outlined.includes("border-outline-variant")).toBe(false);
  });
});


describe("语义 tone", () => {
  it("五个 tone 都落到具体色角色，且未知 tone 回落中性而不是无色", () => {
    for (const tone of ["neutral", "primary", "secondary", "tertiary", "error"]) {
      expect(toneSurface(tone)).toContain("bg-");
      expect(toneText(tone)).toContain("text-");
    }
    expect(toneSurface("critical")).toBe(toneSurface("neutral"));
    expect(toneText(undefined)).toBe(toneText("neutral"));
    expect(toneName("critical")).toBe("neutral");
    expect(toneName("primary")).toBe("primary");
  });

  it("底色用色角色（能被主题包整体替换），不写死色号", () => {
    const all = ["neutral", "primary", "secondary", "tertiary", "error"].map((tone) => toneSurface(tone)).join(" ");
    expect(all).not.toMatch(/#[0-9a-f]{3,8}/i);
    expect(toneSurface("error")).toContain("error");
    expect(toneText("error")).toContain("error");
  });
});


describe("动效令牌", () => {
  it("三档都带减少动效兜底，无障碍回退不会漏", () => {
    for (const scale of ["fast", "standard", "expressive"] as const) {
      expect(motion("colors", scale)).toContain("motion-reduce:transition-none");
    }
  });

  it("档位越高时长越长", () => {
    expect(motion("colors", "fast")).toContain("duration-100");
    expect(motion("colors", "standard")).toContain("duration-200");
    expect(motion("colors", "expressive")).toContain("duration-300");
  });

  it("默认走标准档 + M3 standard 缓动", () => {
    expect(motion()).toContain("transition-colors");
    expect(motion()).toContain("duration-200");
    expect(motion()).toContain("cubic-bezier(0.2,0,0,1)");
  });

  it("弹簧档只作用于 transform，且同样有减少动效兜底", () => {
    expect(SPRING_IN).toContain("transition-transform");
    expect(SPRING_IN).toContain("cubic-bezier(0.34,1.56,0.64,1)");
    expect(SPRING_IN).toContain("motion-reduce:transition-none");
  });

  it("缓动与时长都是闭集，组件不能各写各的", () => {
    expect(Object.keys(DURATION).sort()).toEqual(["expressive", "fast", "standard"]);
    expect(Object.keys(EASING).sort()).toEqual(["expressive", "fast", "standard"]);
  });

  it("未知属性与未知档位都有兜底，不生成空 class", () => {
    expect(motion("width", "standard")).toContain("transition-[width]");
    expect(motion(undefined, undefined)).toContain("transition-colors");
  });
});


describe("一次性动画令牌（REQ-113）", () => {
  it("class 名与 recipes.css 里定义的规则一致", () => {
    // 这两个名字是 tokens.ts 与 recipes.css 之间的契约：只改一边不会报错，
    // 只会静默不播——所以用字面量钉住。
    expect(ENTER).toBe("a2ui-enter");
    expect(POP).toBe("a2ui-pop");
  });

  it("两档节奏不同：进入比数值强调更长，强调不能拖慢连续变化", () => {
    expect(DURATION.expressive).toBe("duration-300");
    expect(DURATION.standard).toBe("duration-200");
  });
});


describe("焦点环令牌", () => {
  it("四要素齐全，不靠调用方各补一半", () => {
    expect(FOCUS_RING).toContain("focus-visible:outline");
    expect(FOCUS_RING).toContain("focus-visible:outline-2");
    expect(FOCUS_RING).toContain("focus-visible:outline-offset-2");
    expect(FOCUS_RING).toContain("focus-visible:outline-primary");
  });

  it("只用 focus-visible，不劫持鼠标点击时的外观", () => {
    expect(FOCUS_RING).not.toMatch(/(?:^|\s)focus:/);
  });
});


describe("界面级强调排版", () => {
  it("三档齐全，且比常规字阶更重、更紧——否则「强调」只是换了个名字", () => {
    for (const scale of ["s", "m", "l"] as const) {
      expect(EMPHASIZED[scale]).toContain("font-semibold");
      expect(EMPHASIZED[scale]).toContain("leading-tight");
      expect(EMPHASIZED[scale]).toContain("tracking-tight");
      // 常规字阶是 font-medium：强调档必须真的更重
      expect(TEXT.display[scale]).toContain("font-medium");
      expect(TEXT.title[scale]).toContain("font-medium");
    }
  });

  it("档位越高字号越大，不出现倒挂", () => {
    expect(EMPHASIZED.s).toContain("text-lg");
    expect(EMPHASIZED.m).toContain("text-xl");
    expect(EMPHASIZED.l).toContain("text-2xl");
  });
});
