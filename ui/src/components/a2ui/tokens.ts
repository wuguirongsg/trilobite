/** A2UI 设计令牌层：把 M3 语义（排版角色 / 形状 / 高度 / 状态层）映射到既有 Tailwind 别名。
 *
 * 为什么要有这一层：组件各写各的 class，会让「同一语义在不同组件里长得不一样」——
 * 这正是实机踩到的坑（卡片标题 text-xs 比正文还小、所有卡片同一个圆角、一列灰砖）。
 * 组件只引用这里的令牌；主题包（feat-a2ui-theme-packs）以后只需填色板，不必再动组件。
 *
 * 尺度按「对话内嵌」收敛，但界面内容必须比聊天元信息更易读：
 * 正文至少 14px，卡片标题 16px，界面标题 24px。
 *
 * 颜色一律引用 tailwind.config.cjs 里已映射的 M3 别名（primary / surface / outline-variant …），
 * 不新增色值。注意暗色主题下 surface 比 surface-container 更暗，层次要用
 * surface-container-lowest（明暗两主题里都最"靠底"）来定义，不要按浅色直觉推断。
 */

export type TextRole = "display" | "headline" | "title" | "body" | "label";
export type Scale = "s" | "m" | "l";

export const TEXT: Record<TextRole, Record<Scale, string>> = {
  display: {
    s: "text-xl font-medium leading-snug",
    m: "text-2xl font-medium leading-snug",
    l: "text-3xl font-medium leading-tight",
  },
  headline: {
    s: "text-lg font-medium leading-snug",
    m: "text-xl font-medium leading-tight",
    l: "text-2xl font-medium leading-tight",
  },
  title: {
    s: "text-sm font-medium",
    m: "text-base font-medium",
    l: "text-lg font-medium",
  },
  body: {
    s: "text-xs leading-relaxed",
    m: "text-sm leading-relaxed",
    l: "text-base leading-relaxed",
  },
  label: {
    s: "text-2xs font-medium",
    m: "text-xs font-medium tracking-wide",
    l: "text-sm font-medium tracking-wide",
  },
};

/** 上标：应用里「分析大纲」那种小号大写 + 宽字距标签 */
export const OVERLINE = "text-2xs font-bold uppercase tracking-widest";

/** 契约里的 Text.variant → 排版角色。
 *
 * catalog.py 声明了 body / title / headline / label 四个取值，渲染器必须逐一兑现——
 * 否则模型表达的层次会在渲染时被悄悄丢掉（2026-10-01 实机：模型用了 headline 与 label，
 * 但渲染器只认 body，整个面板退化成同一字号）。 */
export function textRoleClass(variant: unknown): string {
  switch (variant) {
    case "headline":
      return TEXT.headline.m;
    case "title":
      return TEXT.title.m;
    case "label":
      return TEXT.label.m;
    default:
      return TEXT.body.m;
  }
}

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
  // 强调卡用中间层次而不是 container-high：成排出现时不再是一列灰砖
  filled: "bg-surface-container border border-transparent",
  // 描边用实色 outline-variant：`/40` 这类透明度工具类在 var() 颜色下不生成任何 CSS
  //（R3-3 实测产物里没有 `.border-outline-variant\/40`），留着等于没写颜色。
  elevated: "bg-surface border border-outline-variant shadow-sm",
  // M3 规范里描边组件用 outline 角色（不是 outline-variant）。本应用 outline 为 #cbd5e1、
  // outline-variant 为 #e2e8f0，用后者在白色面板上几乎看不到卡片边界。
  outlined: "bg-surface border border-outline",
};

export const DEFAULT_CARD_VARIANT = "outlined";


/** 语义 tone：强调色预算的唯一出口。
 *
 * 界面主体保持中性灰白，彩色只出现在 Chip / Stat 这类小元素上；且只暴露语义
 * （primary / error …）不暴露色号——这样主题包接入后，同一份界面会自动换调子。
 * 与 sidecar `catalog.py` 的 _TONES 保持一致（闭集，写错会被契约挡下）。
 */
export const TONE_NAMES = ["neutral", "primary", "secondary", "tertiary", "error"] as const;

export function toneName(value: unknown): (typeof TONE_NAMES)[number] {
  return TONE_NAMES.find((tone) => tone === value) ?? "neutral";
}

const TONE_SURFACE: Record<string, string> = {
  neutral: "bg-surface-container text-on-surface-variant",
  primary: "bg-primary/10 text-primary",
  secondary: "bg-secondary/10 text-secondary",
  tertiary: "bg-tertiary/10 text-tertiary",
  error: "bg-error/10 text-error",
};

const TONE_TEXT: Record<string, string> = {
  neutral: "text-on-surface",
  primary: "text-primary",
  secondary: "text-secondary",
  tertiary: "text-tertiary",
  error: "text-error",
};

/** 带底色的小标签（Chip）：未知 tone 回落中性，不静默变成无色块。 */
export function toneSurface(tone: unknown): string {
  return TONE_SURFACE[typeof tone === "string" ? tone : ""] ?? TONE_SURFACE.neutral!;
}

/** 只着色不着底（Stat 的数值）：数值是界面的视觉锚点。 */
export function toneText(tone: unknown): string {
  return TONE_TEXT[typeof tone === "string" ? tone : ""] ?? TONE_TEXT.neutral!;
}


/* ── 动效令牌（REQ-74 / feat-a2ui-expressive-tokens）────────────────────────────
 *
 * 三档语义：fast（即时反馈）/ standard（状态切换）/ expressive（进入与强调）。
 * 每个令牌都带 `motion-reduce:` 兜底：系统开启「减少动态效果」时退化为无过渡，
 * 但状态本身照常变化（颜色 / 位移仍会变，只是不过渡）。
 *
 * 弹簧档只用于「进入 / 强调」，不用于布局位移——位移过冲会让内容短暂错位。
 * 组件不要再写裸 `transition-*`，统一走 `motion()` / `SPRING_IN`。
 */

export type MotionScale = "fast" | "standard" | "expressive";

export type MotionProp = "colors" | "transform" | "opacity" | "all" | "width";

/** M3 standard easing */
const EASE_STANDARD = "ease-[cubic-bezier(0.2,0,0,1)]";
/** M3 emphasized easing（进入 / 强调） */
const EASE_EMPHASIZED = "ease-[cubic-bezier(0.05,0.7,0.1,1)]";
/** 弹簧：轻微过冲，只允许作用于 transform */
const EASE_SPRING = "ease-[cubic-bezier(0.34,1.56,0.64,1)]";

export const DURATION: Record<MotionScale, string> = {
  fast: "duration-100",
  standard: "duration-200",
  expressive: "duration-300",
};

export const EASING: Record<MotionScale, string> = {
  fast: "ease-out",
  standard: EASE_STANDARD,
  expressive: EASE_EMPHASIZED,
};

const TRANSITION_PROP: Record<MotionProp, string> = {
  colors: "transition-colors",
  transform: "transition-transform",
  opacity: "transition-opacity",
  all: "transition-all",
  width: "transition-[width]",
};

/** 组合好的过渡类；未知属性回落 colors，未知档位回落 standard。 */
export function motion(props: MotionProp = "colors", scale: MotionScale = "standard"): string {
  const property = TRANSITION_PROP[props] ?? TRANSITION_PROP.colors;
  const duration = DURATION[scale] ?? DURATION.standard;
  const easing = EASING[scale] ?? EASING.standard;
  return `${property} ${duration} ${easing} motion-reduce:transition-none`;
}

/** 进入 / 强调用的弹簧过渡（只作用于 transform） */
export const SPRING_IN = `transition-transform duration-300 ${EASE_SPRING} motion-reduce:transition-none`;


/* ── 动画令牌（REQ-113）──────────────────────────────────────────────────────
 *
 * 上两档是**过渡**（transition）：状态 A→B 之间插值，值由 React 驱动。
 * 这一档是**动画**（animation）：一次性播放，用于「出现」与「数值变化」两种
 * 没有 A→B 中间态的场合——面板刚挂载、Stat 的数字从 24 跳到 29 都属于这一类，
 * 用 transition 表达不了（没有起始值可插值）。
 *
 * keyframes 不能由 Tailwind 类名表达，本体在 themes/recipes.css：
 *   .a2ui-enter → a2ui-enter   淡入 + 上移 4px（只上移，不左右位移，避免内容错位）
 *   .a2ui-pop   → a2ui-pop     数值一次性强调（放大 6% 再回弹）
 * 两处时长/缓动与 DURATION/EASING 同源，改这里要同步改 CSS（有单测钉住 class 名）。
 *
 * 减少动态效果：CSS 侧在 prefers-reduced-motion 下把 animation 置 none，
 * 元素直接呈现终态——信息不丢，只是不播。
 */
export const ENTER = "a2ui-enter";
export const POP = "a2ui-pop";


/* ── 焦点环（REQ-74 / feat-a2ui-expressive-tokens）───────────────────────────
 *
 * 焦点环不是装饰：键盘用户必须看得见焦点落在哪个控件上，验收里那条
 * 「可用且键盘可达」靠它成立。
 *
 * 此前这段类名在 formFlags.ts（Tabs）与 choice.tsx（选项）各拼了一份，
 * recipes.css 里又写了两条等价规则，值相同但**四处漂移**。现在收敛到这一处；
 * CSS 侧那两条规则用同一组值，由单测钉住不许各自演化。
 */
export const FOCUS_RING =
  "focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary";


/* ── 界面级强调排版（REQ-74 / feat-a2ui-expressive-tokens）────────────────────
 *
 * TEXT 是「读得舒服」的字阶；这一档是「造视觉焦点」的那一档——同字号下更重、字距更紧、
 * 行高更紧（M3 Expressive 的 emphasized type）。
 *
 * 只给界面级锚点用：分组标题、关键数字。正文跟着用它只会让整块界面一起变吵——
 * 「全是强调就等于没有强调」，与强调色预算是同一条纪律。
 */
export const EMPHASIZED: Record<Scale, string> = {
  s: "text-lg font-semibold leading-tight tracking-tight",
  m: "text-xl font-semibold leading-tight tracking-tight",
  l: "text-2xl font-semibold leading-tight tracking-tight",
};
