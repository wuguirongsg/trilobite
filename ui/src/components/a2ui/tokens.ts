/** A2UI 设计令牌层：把 M3 语义（排版角色 / 形状 / 高度 / 状态层）映射到既有 Tailwind 别名。
 *
 * 为什么要有这一层：组件各写各的 class，会让「同一语义在不同组件里长得不一样」——
 * 这正是实机踩到的坑（卡片标题 text-xs 比正文还小、所有卡片同一个圆角、一列灰砖）。
 * 组件只引用这里的令牌；主题包（feat-a2ui-theme-packs）以后只需填色板，不必再动组件。
 *
 * 尺度按「对话内嵌」收敛：M3 的 display/headline 只给界面级标题用，
 * 卡片标题从 title 起、正文用 body，不把聊天流撑成海报。
 *
 * 颜色一律引用 tailwind.config.cjs 里已映射的 M3 别名（primary / surface / outline-variant …），
 * 不新增色值。注意暗色主题下 surface 比 surface-container 更暗，层次要用
 * surface-container-lowest（明暗两主题里都最"靠底"）来定义，不要按浅色直觉推断。
 */

export type TextRole = "display" | "headline" | "title" | "body" | "label";
export type Scale = "s" | "m" | "l";

export const TEXT: Record<TextRole, Record<Scale, string>> = {
  display: {
    s: "text-lg font-medium leading-snug",
    m: "text-xl font-medium leading-snug",
    l: "text-2xl font-medium leading-tight",
  },
  headline: {
    s: "text-base font-medium leading-snug",
    m: "text-lg font-medium leading-tight",
    l: "text-xl font-medium leading-tight",
  },
  title: {
    // 与应用既有卡片标题一致（AnalysisCard 用 text-sm font-medium）
    s: "text-xs font-medium",
    m: "text-sm font-medium",
    l: "text-base font-medium",
  },
  body: {
    s: "text-2xs leading-relaxed",
    // 与应用正文一致（MessageBubble 用 text-xs sm:text-[13px]）
    m: "text-xs sm:text-[13px] leading-relaxed",
    l: "text-sm leading-relaxed",
  },
  label: {
    s: "text-2xs font-medium",
    m: "text-2xs sm:text-xs font-medium tracking-wide",
    l: "text-xs font-medium tracking-wide",
  },
};

/** 上标：应用里「分析大纲」那种小号大写 + 宽字距标签 */
export const OVERLINE = "text-2xs font-bold uppercase tracking-widest";

export type Shape = "none" | "xs" | "s" | "m" | "l" | "xl" | "full";

/** 形状档位（对应 tailwind.config.cjs 的 borderRadius）。嵌套时子级用更小档位。 */
export const SHAPE: Record<Shape, string> = {
  none: "rounded-none",
  xs: "rounded-sm", // 2px
  s: "rounded", // 4px
  m: "rounded-lg", // 8px：嵌在容器里的小块
  l: "rounded-xl", // 12px：卡片 / 面板（与应用卡片一致）
  xl: "rounded-2xl", // 16px
  full: "rounded-full",
};

/** M3 高度级别（0 = 贴地）。对话内只到 1 级，避免层层阴影。 */
export const ELEVATION = ["", "shadow-sm", "shadow", "shadow-md"] as const;

/** 交互态：用实色容器令牌叠加，不用透明度修饰——var() 颜色叠透明度容易出现意外结果。 */
export const STATE_LAYER = "hover:bg-surface-container active:bg-surface-container-high";

/** 强调色预算：一块界面最多一处 accent（标题栏或关键指标） */
export const ACCENT = {
  overline: "text-primary/70",
  text: "text-primary",
  indicator: "border-primary",
} as const;

/** 布局间距与对齐（闭集；模型取值先经契约层校验，这里只做渲染期兜底） */
export const SPACE: Record<string, string> = {
  none: "gap-0",
  xs: "gap-1",
  s: "gap-2",
  m: "gap-3",
  l: "gap-5",
  xl: "gap-7",
};

export const ALIGN: Record<string, string> = {
  start: "items-start",
  center: "items-center",
  end: "items-end",
  stretch: "items-stretch",
};

export const DEFAULT_SPACE = "m";
export const DEFAULT_ALIGN = "stretch";

/** 卡片变体 → 表面层次。
 *  默认 outlined：成排出现的卡片用 filled 会变成一块块灰砖（实机踩到）。
 *  filled 留给"单独一块需要强调"的场景。 */
export const CARD_VARIANT: Record<string, string> = {
  filled: "bg-surface-container-high border border-transparent",
  elevated: "bg-surface border border-outline-variant/40 shadow-sm",
  outlined: "bg-surface border border-outline-variant",
};

export const DEFAULT_CARD_VARIANT = "outlined";
