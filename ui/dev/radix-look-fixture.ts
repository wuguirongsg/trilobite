/** "官网观感"对照切片的共用内容（开发期，不进生产构建）。
 *
 * 同一份内容表达两次：
 * - 右侧：**手工受控构图**，只用我们自己的 CSS + Radix 色阶的值（`@radix-ui/colors/*.css`），
 *   不引 `@radix-ui/themes/styles.css`（那是 713 KB 的组件库 CSS）。
 * - 左侧：用现有 A2UI 目录里最接近的组件表达同一件事（模型今天真正能生成的形状）。
 *
 * 目的：把「视觉可达性」（自有 CSS 能不能做出这个观感）与「生成可达性」
 * （模型能不能被约束成这个构图）分开看。本切片只回答前者。
 */
import type { A2uiComponentDef, A2uiSurfaceSnapshot } from "../src/components/a2ui/types";

export interface TeamMember {
  name: string;
  email: string;
  initial: string;
  tone: "slate" | "sage" | "blue" | "amber";
}

export const teamMembers: TeamMember[] = [
  { name: "Emmeline Labrie", email: "emmeline.labrie@example.com", initial: "E", tone: "slate" },
  { name: "Zac Wight", email: "zac.wight@example.com", initial: "Z", tone: "sage" },
  { name: "Poppy Nicholls", email: "poppy.nicholls@example.com", initial: "P", tone: "amber" },
  { name: "Da-Xia Wu", email: "da-xia.wu@example.com", initial: "D", tone: "blue" },
  { name: "Marisa Palermo", email: "marisa.palermo@example.com", initial: "M", tone: "slate" },
];

export interface NotifyGroup {
  title: string;
  description: string;
  channels: Array<{ label: string; on: boolean }>;
}

export const notifyGroups: NotifyGroup[] = [
  {
    title: "Comments",
    description: "当有人评论或提及你的文档时收到通知。",
    channels: [
      { label: "推送", on: true },
      { label: "邮件", on: true },
      { label: "Slack", on: false },
    ],
  },
  {
    title: "Favorites",
    description: "收藏项有活动时收到通知。",
    channels: [
      { label: "推送", on: true },
      { label: "邮件", on: true },
      { label: "Slack", on: false },
    ],
  },
  {
    title: "New documents",
    description: "团队创建新文档时收到通知。",
    channels: [
      { label: "推送", on: true },
      { label: "邮件", on: true },
      { label: "Slack", on: false },
    ],
  },
];

/* ── 左侧：同一份内容，用现有 A2UI 目录表达 ────────────────────────────────
   目录里没有 Avatar / Switch / Badge，所以「成员」只能落成一行文本、
   「通知通道」只能落成文字里的开/关——这正是缺口所在，故意不美化。 */

const components: A2uiComponentDef[] = [
  { id: "root", component: "Column", props: { children: ["cardTeam", "cardNotify"], gap: "m" } },

  { id: "cardTeam", component: "Card", props: {
    title: "Your team", variant: "outlined",
    children: ["teamDesc", "inviteRow", "teamList"],
  } },
  { id: "teamDesc", component: "Text", props: { text: "邀请并管理团队成员。", variant: "label" } },
  { id: "inviteRow", component: "Row", props: { children: ["inviteField", "inviteBtn"], gap: "s", align: "center" } },
  { id: "inviteField", component: "TextField", props: { placeholder: "邮箱地址" } },
  { id: "inviteBtn", component: "Button", props: {
    label: "邀请", variant: "primary", action: { name: "look-invite", context: { demo: true } },
  } },
  { id: "teamList", component: "List", props: { density: "compact", children: teamMembers.map((_, i) => `member-${i}`) } },
  ...teamMembers.map((member, i) => ({
    id: `member-${i}`,
    component: "Text" as const,
    props: { text: `**${member.name}** · ${member.email}` },
  })),

  { id: "cardNotify", component: "Card", props: {
    title: "Notifications", variant: "outlined",
    children: ["notifyDesc", "notifyList"],
  } },
  { id: "notifyDesc", component: "Text", props: { text: "管理通知设置。", variant: "label" } },
  { id: "notifyList", component: "List", props: { density: "standard", children: notifyGroups.map((_, i) => `notify-${i}`) } },
  ...notifyGroups.map((group, i) => ({
    id: `notify-${i}`,
    component: "Text" as const,
    props: {
      text: `**${group.title}** — ${group.description}\n\n${group.channels
        .map((channel) => `${channel.label}：${channel.on ? "开" : "关"}`)
        .join(" · ")}`,
    },
  })),
];

export const a2uiLookSnapshot: A2uiSurfaceSnapshot = {
  surfaceId: "look-compare",
  revision: 1,
  themeId: "neutral",
  title: "团队与通知",
  summary: "同一份内容用现有 A2UI 目录表达",
  components,
  dataModel: {},
};
