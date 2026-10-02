/** A2UI 基础组件（文本 / 图标 / 图片 / 分隔线 / 按钮 / 输入框）。
 *
 * 视觉全部走既有 M3 令牌（Tailwind 别名 primary / surface / outline-variant …），
 * 不引入新的样式体系，也不接受来自模型的任意样式字符串。
 */

import { useState } from "react";
import type { ReactNode } from "react";
import {
  ArrowLeft,
  ArrowRight,
  Book,
  Calendar,
  Check,
  ChevronDown,
  ChevronRight,
  Clock,
  Code,
  Copy,
  Download,
  Edit,
  ExternalLink,
  Eye,
  File,
  Folder,
  Heart,
  Info,
  Link,
  List,
  Lock,
  Mail,
  MapPin,
  Minus,
  Moon,
  Pause,
  Phone,
  Play,
  Plus,
  RefreshCw,
  Search,
  Send,
  Settings,
  Share,
  Shield,
  Star,
  Sun,
  Tag,
  Terminal,
  Trash,
  Upload,
  User,
  X,
  Zap,
} from "lucide-react";
import { MarkdownContent } from "../../agent/MarkdownContent";
import { resolveBinding, safeLabel } from "../surfaceModel";
import { SHAPE, STATE_LAYER, TEXT, textRoleClass } from "../tokens";
import type { A2uiNodeProps } from "../catalog";

/** 与 sidecar `tlb_agent/a2ui/catalog.py` 的 ICON_NAMES 一一对应（改动必须同时改两处）。
 *  sidecar 侧的测试会核对每个名字在已安装的 lucide-react 中真实存在。 */
const A2UI_ICONS: Record<string, React.ElementType> = {
  check: Check,
  x: X,
  plus: Plus,
  minus: Minus,
  search: Search,
  settings: Settings,
  user: User,
  star: Star,
  heart: Heart,
  info: Info,
  calendar: Calendar,
  clock: Clock,
  file: File,
  folder: Folder,
  terminal: Terminal,
  mail: Mail,
  phone: Phone,
  "map-pin": MapPin,
  play: Play,
  pause: Pause,
  "refresh-cw": RefreshCw,
  download: Download,
  upload: Upload,
  edit: Edit,
  trash: Trash,
  copy: Copy,
  list: List,
  "external-link": ExternalLink,
  "arrow-right": ArrowRight,
  "arrow-left": ArrowLeft,
  "chevron-down": ChevronDown,
  "chevron-right": ChevronRight,
  sun: Sun,
  moon: Moon,
  book: Book,
  code: Code,
  lock: Lock,
  link: Link,
  send: Send,
  share: Share,
  shield: Shield,
  tag: Tag,
  zap: Zap,
  eye: Eye,
};

const ICON_SIZES: Record<string, string> = {
  s: "h-3.5 w-3.5",
  m: "h-4 w-4",
  l: "h-5 w-5",
};

function asText(value: unknown): string {
  return typeof value === "string" ? value : "";
}

/** 只允许 https/http/协议相对/相对路径；其他 scheme 一律拒绝（fail closed）。 */
export function isAllowedImageSrc(src: string): boolean {
  const trimmed = src.trim();
  if (!trimmed) return false;
  if (/^(https?:)?\/\//i.test(trimmed)) return true;
  if (/^[a-z][a-z0-9+.-]*:/i.test(trimmed)) return false;
  return true;
}

export function A2uiText({ props, ctx }: A2uiNodeProps): ReactNode {
  const text = resolveBinding(props.text, ctx.dataModel) || asText(props.text);
  if (!text) return null;
  return (
    <div className={`a2ui-text ${textRoleClass(props.variant)} text-on-surface`} data-a2ui-text-role={typeof props.variant === "string" ? props.variant : "body"}>
      <MarkdownContent content={text} inheritTypography />
    </div>
  );
}

/** 图标复用入口：同一份白名单与尺寸档，颜色交给调用方（Chip 等需要跟随 tone）。 */
export function A2uiGlyph({
  name,
  size = "s",
  className = "text-on-surface-variant",
}: {
  name: unknown;
  size?: string;
  className?: string;
}): ReactNode {
  const Glyph = A2UI_ICONS[asText(name)];
  if (!Glyph) return null;
  const sizeClass = ICON_SIZES[asText(size)] ?? ICON_SIZES.m;
  return <Glyph className={`${sizeClass} shrink-0 ${className}`} aria-hidden />;
}

export function A2uiIcon({ props }: A2uiNodeProps): ReactNode {
  const name = asText(props.name);
  if (!A2UI_ICONS[name]) {
    return (
      <span
        className={`inline-flex h-4 w-4 items-center justify-center ${SHAPE.full} border border-outline-variant text-[9px] text-on-surface-variant`}
        title={`未知图标：${safeLabel(name) || "未命名"}`}
        aria-hidden
      >
        ?
      </span>
    );
  }
  return <A2uiGlyph name={name} size={asText(props.size)} />;
}

/** 图片占宽档：缩略图靠它收敛——不给档位时一张图会吃掉半屏（电商样本的教训）。 */
const IMAGE_SIZES: Record<string, string> = {
  s: "max-w-[96px]",
  m: "max-w-[160px]",
  l: "max-w-[280px]",
  full: "",
};

/** 形状档：给了 ratio 就用固定比例 + 裁切填满，这样多条目并排时高度可预测。 */
const IMAGE_RATIOS: Record<string, string> = {
  "1:1": "aspect-square",
  "4:3": "aspect-[4/3]",
  "16:9": "aspect-video",
  "3:4": "aspect-[3/4]",
};

export function A2uiImage({ props }: A2uiNodeProps): ReactNode {
  const src = asText(props.src);
  const alt = asText(props.alt);
  if (!isAllowedImageSrc(src)) {
    // 不回显原始地址：只报出被拒的 scheme，避免把敌意字符串写进界面
    const scheme = /^([a-z][a-z0-9+.-]*):/i.exec(src.trim())?.[1]?.toLowerCase() ?? "";
    return (
      <div
        className={`${SHAPE.m} border border-dashed border-outline-variant px-3 py-2 ${TEXT.body.s} text-on-surface-variant`}
      >
        不支持的图片来源，已跳过{scheme ? `（scheme: ${scheme}）` : ""}
      </div>
    );
  }
  const sizeClass = IMAGE_SIZES[asText(props.size)] ?? "";
  const ratioClass = IMAGE_RATIOS[asText(props.ratio)];
  if (ratioClass) {
    return (
      <div className={`a2ui-image w-full ${sizeClass}`}>
        <img
          src={src}
          alt={alt}
          className={`${ratioClass} w-full ${SHAPE.m} border border-outline-variant/60 object-cover`}
          loading="lazy"
        />
      </div>
    );
  }
  return (
    <img
      src={src}
      alt={alt}
      className={`a2ui-image max-h-72 w-full ${sizeClass} ${SHAPE.m} border border-outline-variant/60 object-contain`}
      loading="lazy"
    />
  );
}

export function A2uiDivider(): ReactNode {
  return <div role="separator" className="h-px w-full bg-outline-variant" />;
}

const BUTTON_VARIANTS: Record<string, string> = {
  primary: "bg-primary text-on-primary border border-transparent hover:bg-primary/90",
  tonal:
    "bg-primary-container text-on-primary-container border border-transparent hover:bg-primary-container/80",
  outline: `bg-transparent text-primary border border-outline ${STATE_LAYER}`,
  borderless: `bg-transparent text-primary border border-transparent ${STATE_LAYER}`,
};

export function A2uiButton({ id, props, ctx }: A2uiNodeProps): ReactNode {
  const label = asText(props.label) || "按钮";
  const variant = BUTTON_VARIANTS[asText(props.variant)] ?? BUTTON_VARIANTS.primary!;
  const icon = asText(props.icon);
  const Glyph = icon ? A2UI_ICONS[icon] : undefined;
  const action = props.action && typeof props.action === "object" ? props.action : null;
  const actionName = action ? asText((action as Record<string, unknown>).name) : "";
  const rawContext = action ? (action as Record<string, unknown>).context : undefined;
  const context =
    rawContext && typeof rawContext === "object" ? (rawContext as Record<string, unknown>) : {};
  const [pending, setPending] = useState(false);
  // L2 提交型：只有"绑定了动作 + 宿主已接提交通道 + 这张卡片还是最新修订"才可点。
  // 其余情况保持可见但禁用并写明原因——比"点了没反应"更容易解释。
  const usable = Boolean(actionName) && Boolean(ctx.submit) && ctx.canSubmit !== false;
  // 已提交过（幂等键命中）与"正在提交"是两件事：前者一直保持，后者只到本轮结束。
  const alreadySubmitted = Boolean(actionName) && (ctx.isSubmitted?.(id, actionName) ?? false);
  const disabled = !usable || pending || alreadySubmitted;
  const title = !actionName
    ? "该按钮未绑定动作"
    : alreadySubmitted
      ? `已提交「${actionName}」，不会重复执行`
      : pending
        ? "正在提交…"
        : disabled && ctx.submitHint
          ? ctx.submitHint
          : `提交「${actionName}」`;
  return (
    <button
      type="button"
      disabled={disabled}
      title={title}
      onClick={() => {
        if (disabled || !ctx.submit || !actionName) return;
        setPending(true);
        // 提交会起一轮 run：pending 维持到该轮结束，避免同一个按钮被连点两次。
        void Promise.resolve(
          ctx.submit({
            surfaceId: ctx.surfaceId ?? "",
            componentId: id,
            revision: ctx.revision ?? 0,
            actionName,
            context,
          }),
        ).finally(() => setPending(false));
      }}
      className={`a2ui-button inline-flex items-center gap-1.5 ${SHAPE.full} px-4 py-2 transition-colors disabled:cursor-not-allowed disabled:bg-surface-container disabled:text-on-surface-variant disabled:border-outline-variant ${TEXT.label.l} ${variant}`}
    >
      {Glyph ? <Glyph className="h-3.5 w-3.5" aria-hidden /> : null}
      {label}
      {alreadySubmitted ? <span className="text-xs opacity-80">✓ 已提交</span> : null}
    </button>
  );
}

export function A2uiTextField({ id, props, ctx }: A2uiNodeProps): ReactNode {
  const label = asText(props.label);
  const placeholder = asText(props.placeholder);
  const inputType = asText(props.inputType) || "text";
  const type = inputType === "number" || inputType === "date" ? inputType : "text";
  const [value, setValue] = useState(() => resolveBinding(props.value, ctx.dataModel));
  const inputId = `a2ui-field-${id}`;
  return (
    <label className="flex flex-col gap-1" htmlFor={inputId}>
      {label ? (
        <span className={`${TEXT.label.m} text-on-surface-variant`}>
          {label}
          {props.required ? <span className="text-error"> *</span> : null}
        </span>
      ) : null}
      <input
        id={inputId}
        type={type}
        value={value}
        placeholder={placeholder}
        onChange={(event) => setValue(event.target.value)}
        className={`a2ui-field w-full ${SHAPE.m} border border-outline bg-surface-container-lowest px-3 py-2 text-sm text-on-surface outline-none transition-colors placeholder:text-on-surface-variant focus:border-primary focus:ring-1 focus:ring-primary/30`}
      />
    </label>
  );
}
