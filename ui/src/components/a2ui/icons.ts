/** A2UI 图标适配注册表：A2UI 组件取图标的**唯一入口**。
 *
 * 背景（R2 / REQ-68，2026-10-05）：A2UI 图标白名单原本直连 lucide-react。为统一线性语言，
 * 本层逐键改接 `@radix-ui/react-icons`；Radix 无语义等价者保留 lucide **局部回退**——
 * 不用形状相近但含义不同的图形充数（例如 BookmarkIcon 是书签，顶替不了 book）。
 *
 * 不变量：
 * - 模型侧仍只见 `sidecar/tlb_agent/a2ui/catalog.py` 的 44 个语义名白名单，看不到底层用哪套库；
 * - 新增语义键必须同时改 sidecar `ICON_NAMES`、本注册表与契约测试；
 * - 图标颜色一律走 `currentColor`（Radix 用 fill、lucide 用 stroke，都跟随文字色），
 *   需要跟随 tone 的调用方（Chip 等）继续在 className 里给色。
 *
 * 覆盖情况：44 键中 38 键用 Radix，6 键保留 lucide 回退（book / folder / map-pin / shield /
 * tag / terminal）。是否进一步收敛到单库，留给 R5 按覆盖率与观感决定。
 */

import type { ElementType } from "react";
import {
  ArrowLeftIcon,
  ArrowRightIcon,
  CalendarIcon,
  CheckIcon,
  ChevronDownIcon,
  ChevronRightIcon,
  ClockIcon,
  CodeIcon,
  CopyIcon,
  Cross2Icon,
  DownloadIcon,
  EnvelopeClosedIcon,
  ExternalLinkIcon,
  EyeOpenIcon,
  FileIcon,
  GearIcon,
  HeartIcon,
  InfoCircledIcon,
  LightningBoltIcon,
  Link2Icon,
  ListBulletIcon,
  LockClosedIcon,
  MagnifyingGlassIcon,
  MinusIcon,
  MobileIcon,
  MoonIcon,
  PaperPlaneIcon,
  PauseIcon,
  Pencil1Icon,
  PersonIcon,
  PlayIcon,
  PlusIcon,
  ReloadIcon,
  Share1Icon,
  StarIcon,
  SunIcon,
  TrashIcon,
  UploadIcon,
} from "@radix-ui/react-icons";
import {
  Book,
  Building2,
  Cloud,
  Droplet,
  Folder,
  MapPin,
  Plane,
  Shield,
  ShoppingBag,
  Tag,
  Terminal,
  Thermometer,
  TrainFront,
  TrendingUp,
  Utensils,
  Wind,
} from "lucide-react";

export type A2uiIconLib = "radix" | "lucide";

export interface A2uiIconEntry {
  /** 底层实现库 */
  lib: A2uiIconLib;
  /** 该库里的真实导出名（写错 = 运行时静默降级，故逐键显式记录） */
  export: string;
  /** 若为 lucide 回退，写明为什么不用 Radix */
  note?: string;
  Comp: ElementType;
}

/** 语义名 → 实现。键必须与 sidecar `catalog.py` 的 `ICON_NAMES` 完全一致。 */
export const A2UI_ICONS: Record<string, A2uiIconEntry> = {
  check: { lib: "radix", export: "CheckIcon", Comp: CheckIcon },
  x: { lib: "radix", export: "Cross2Icon", Comp: Cross2Icon },
  plus: { lib: "radix", export: "PlusIcon", Comp: PlusIcon },
  minus: { lib: "radix", export: "MinusIcon", Comp: MinusIcon },
  search: { lib: "radix", export: "MagnifyingGlassIcon", Comp: MagnifyingGlassIcon },
  settings: { lib: "radix", export: "GearIcon", Comp: GearIcon },
  user: { lib: "radix", export: "PersonIcon", Comp: PersonIcon },
  star: { lib: "radix", export: "StarIcon", Comp: StarIcon },
  heart: { lib: "radix", export: "HeartIcon", Comp: HeartIcon },
  info: { lib: "radix", export: "InfoCircledIcon", Comp: InfoCircledIcon },
  calendar: { lib: "radix", export: "CalendarIcon", Comp: CalendarIcon },
  clock: { lib: "radix", export: "ClockIcon", Comp: ClockIcon },
  file: { lib: "radix", export: "FileIcon", Comp: FileIcon },
  folder: {
    lib: "lucide",
    export: "Folder",
    note: "Radix Icons 无文件夹图标，回退 lucide",
    Comp: Folder,
  },
  terminal: {
    lib: "lucide",
    export: "Terminal",
    note: "Radix Icons 无终端图标，回退 lucide",
    Comp: Terminal,
  },
  mail: { lib: "radix", export: "EnvelopeClosedIcon", Comp: EnvelopeClosedIcon },
  phone: { lib: "radix", export: "MobileIcon", Comp: MobileIcon },
  "map-pin": {
    lib: "lucide",
    export: "MapPin",
    note: "Radix 只有图钉/别针（DrawingPin/SewingPin），不是定位标，含义不同",
    Comp: MapPin,
  },
  play: { lib: "radix", export: "PlayIcon", Comp: PlayIcon },
  pause: { lib: "radix", export: "PauseIcon", Comp: PauseIcon },
  "refresh-cw": { lib: "radix", export: "ReloadIcon", Comp: ReloadIcon },
  download: { lib: "radix", export: "DownloadIcon", Comp: DownloadIcon },
  upload: { lib: "radix", export: "UploadIcon", Comp: UploadIcon },
  edit: { lib: "radix", export: "Pencil1Icon", Comp: Pencil1Icon },
  trash: { lib: "radix", export: "TrashIcon", Comp: TrashIcon },
  copy: { lib: "radix", export: "CopyIcon", Comp: CopyIcon },
  list: { lib: "radix", export: "ListBulletIcon", Comp: ListBulletIcon },
  "external-link": { lib: "radix", export: "ExternalLinkIcon", Comp: ExternalLinkIcon },
  "arrow-right": { lib: "radix", export: "ArrowRightIcon", Comp: ArrowRightIcon },
  "arrow-left": { lib: "radix", export: "ArrowLeftIcon", Comp: ArrowLeftIcon },
  "chevron-down": { lib: "radix", export: "ChevronDownIcon", Comp: ChevronDownIcon },
  "chevron-right": { lib: "radix", export: "ChevronRightIcon", Comp: ChevronRightIcon },
  sun: { lib: "radix", export: "SunIcon", Comp: SunIcon },
  moon: { lib: "radix", export: "MoonIcon", Comp: MoonIcon },
  book: {
    lib: "lucide",
    export: "Book",
    note: "Radix 只有 BookmarkIcon（书签），不是书，含义不同",
    Comp: Book,
  },
  code: { lib: "radix", export: "CodeIcon", Comp: CodeIcon },
  lock: { lib: "radix", export: "LockClosedIcon", Comp: LockClosedIcon },
  link: { lib: "radix", export: "Link2Icon", Comp: Link2Icon },
  send: { lib: "radix", export: "PaperPlaneIcon", Comp: PaperPlaneIcon },
  share: { lib: "radix", export: "Share1Icon", Comp: Share1Icon },
  shield: {
    lib: "lucide",
    export: "Shield",
    note: "Radix Icons 无盾牌图标，回退 lucide",
    Comp: Shield,
  },
  tag: {
    lib: "lucide",
    export: "Tag",
    note: "Radix Icons 无标签图标，回退 lucide",
    Comp: Tag,
  },
  zap: { lib: "radix", export: "LightningBoltIcon", Comp: LightningBoltIcon },
  eye: { lib: "radix", export: "EyeOpenIcon", Comp: EyeOpenIcon },
  // 业务语义图标（REQ-110）：Radix Icons 覆盖的是 UI 通用符号，没有温度 / 水滴 / 风向
  // 这类内容语义。这一批全部走 lucide —— 宁可回退，也不拿形状相近的图形充数
  //（例如 PaperPlane 是"发送"，替代不了 plane）。
  droplet: {
    lib: "lucide",
    export: "Droplet",
    note: "Radix Icons 无水滴图标，回退 lucide",
    Comp: Droplet,
  },
  thermometer: {
    lib: "lucide",
    export: "Thermometer",
    note: "Radix Icons 无温度计图标，回退 lucide",
    Comp: Thermometer,
  },
  wind: {
    lib: "lucide",
    export: "Wind",
    note: "Radix Icons 无风图标，回退 lucide",
    Comp: Wind,
  },
  cloud: {
    lib: "lucide",
    export: "Cloud",
    note: "Radix Icons 无云图标，回退 lucide",
    Comp: Cloud,
  },
  "trending-up": {
    lib: "lucide",
    export: "TrendingUp",
    note: "Radix Icons 无趋势线图标，回退 lucide",
    Comp: TrendingUp,
  },
  "shopping-bag": {
    lib: "lucide",
    export: "ShoppingBag",
    note: "Radix Icons 无购物袋图标，回退 lucide",
    Comp: ShoppingBag,
  },
  plane: {
    lib: "lucide",
    export: "Plane",
    note: "Radix 只有 PaperPlaneIcon（纸飞机 = 发送），含义不同，回退 lucide",
    Comp: Plane,
  },
  train: {
    lib: "lucide",
    export: "TrainFront",
    note: "Radix Icons 无列车图标，回退 lucide",
    Comp: TrainFront,
  },
  utensils: {
    lib: "lucide",
    export: "Utensils",
    note: "Radix Icons 无餐具图标，回退 lucide",
    Comp: Utensils,
  },
  building: {
    lib: "lucide",
    export: "Building2",
    note: "Radix Icons 无楼宇图标，回退 lucide",
    Comp: Building2,
  },
};

/** 解析语义名 → 图标组件；未知名字返回 undefined（调用方给可解释占位，不白屏）。 */
export function resolveA2uiIcon(name: unknown): ElementType | undefined {
  if (typeof name !== "string") return undefined;
  return A2UI_ICONS[name]?.Comp;
}
