/** 组件目录（前端侧）：组件名 → React 渲染函数。
 *
 * 与 sidecar `tlb_agent/a2ui/catalog.py` 的 COMPONENTS 白名单必须保持一致：
 * 后端负责"能不能收"，这里负责"能不能画"。前端多出或少一个组件都会让
 * surface 落到降级卡片，而不是静默丢失内容。
 */

import type { ReactNode } from "react";
import {
  A2uiButton,
  A2uiDivider,
  A2uiIcon,
  A2uiImage,
  A2uiText,
  A2uiTextField,
} from "./components/primitives";
import {
  A2uiCard,
  A2uiColumn,
  A2uiList,
  A2uiRow,
  A2uiTabs,
} from "./components/containers";
import { A2uiChoiceGroup } from "./components/choice";
import { A2uiForm } from "./components/form";
import { A2uiAvatar, A2uiChip, A2uiSection, A2uiStat } from "./components/expressive";
import { A2uiDataTable, A2uiProgress } from "./components/data";
import { A2uiEntityItem, A2uiLink } from "./components/entity";
import { A2uiNewsItem } from "./components/editorial";
import type { A2uiSubmitRequest } from "./submit";

export interface A2uiRenderContext {
  dataModel: Record<string, unknown>;
  /** L2：本卡片所属的 surface 与它渲染时的修订（提交时要原样带上）。 */
  surfaceId?: string;
  revision?: number;
  /** 宿主注册的提交通道；未注册（独立预览 / 测试）时按钮保持禁用。 */
  submit?: ((request: A2uiSubmitRequest) => void | Promise<void>) | null;
  /** false = 这张卡片已被后续更新取代，旧按钮不该还能点。 */
  canSubmit?: boolean;
  /** 不能提交时的**具体原因**，会作为禁用说明显示在按钮上（比静默变灰好解释）。 */
  submitHint?: string;
  /** true = 这颗按钮已经提交过：同一动作重复点击不会再执行（幂等键命中）。 */
  isSubmitted?: (componentId: string, actionName: string) => boolean;
  /** L1：把一个 local 动作作用到本地 dataModel（不提交、不起 run、不花 token）。 */
  localAction?: (action: { op: string; path: string; value?: unknown }) => void;
}

export interface A2uiNodeProps {
  id: string;
  component: string;
  props: Record<string, unknown>;
  /** 已解析好的子节点（数组形式，便于 Tabs/List 按下标取用）。 */
  childNodes: ReactNode[];
  ctx: A2uiRenderContext;
}

export const A2UI_COMPONENTS: Record<string, (node: A2uiNodeProps) => ReactNode> = {
  Text: A2uiText,
  Icon: A2uiIcon,
  Image: A2uiImage,
  Divider: A2uiDivider,
  Row: A2uiRow,
  Column: A2uiColumn,
  List: A2uiList,
  Card: A2uiCard,
  Button: A2uiButton,
  TextField: A2uiTextField,
  Tabs: A2uiTabs,
  Chip: A2uiChip,
  Stat: A2uiStat,
  Section: A2uiSection,
  NewsItem: A2uiNewsItem,
  EntityItem: A2uiEntityItem,
  Link: A2uiLink,
  Progress: A2uiProgress,
  DataTable: A2uiDataTable,
  ChoiceGroup: A2uiChoiceGroup,
  Form: A2uiForm,
  Avatar: A2uiAvatar,
};

export const A2UI_COMPONENT_NAMES: readonly string[] = Object.keys(A2UI_COMPONENTS);
