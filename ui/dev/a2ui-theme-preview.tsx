/** Dev-only fixed-content matrix for comparing A2UI visual recipes. */
import React from "react";
import { createRoot } from "react-dom/client";
import "../src/App.css";
import { A2uiSurfaceCard } from "../src/components/a2ui/A2uiSurface";
import type { A2uiComponentDef, A2uiSurfaceSnapshot } from "../src/components/a2ui/types";
import { useThemeStore } from "../src/stores/themeStore";

const components: A2uiComponentDef[] = [
  { id: "root", component: "Column", props: { children: ["lead", "world"] } },
  { id: "lead", component: "NewsItem", props: {
    headline: "城市更新计划公布首批公共空间",
    summary: "市政部门公布了首批改造地点与实施时间表。计划优先连接社区公园、步行道路和公共交通站点，后续方案将开放公众反馈。",
    source: "界面测试媒体", time: "2026-10-01T09:20:00+08:00", category: "城市 · 头条",
    url: "https://example.com/lead", prominence: "lead",
  } },
  { id: "world", component: "Section", props: { title: "更多进展", subtitle: "交通、科技与社区", variant: "editorial", children: ["list"] } },
  { id: "list", component: "List", props: { density: "compact", children: ["transport", "tech"] } },
  { id: "transport", component: "NewsItem", props: {
    headline: "轨道交通公布新的换乘指引", summary: "新版指引简化了站内换乘路径，并补充无障碍设施信息。",
    source: "界面测试媒体", time: "2026-10-01T08:40:00+08:00", category: "交通", url: "https://example.com/transport",
  } },
  { id: "tech", component: "NewsItem", props: {
    headline: "开放数据平台新增空气质量指标", summary: "公众现在可以查看分区监测结果，以及过去一周的变化趋势。",
    source: "界面测试媒体", time: "2026-09-30T18:10:00+08:00", category: "科技", url: "https://example.com/tech",
  } },
];

const comparisonComponents: A2uiComponentDef[] = [
  { id: "root", component: "Column", props: { children: ["intro", "metrics", "options", "table"] } },
  { id: "intro", component: "Text", props: { text: "根据费用、速度和维护成本比较三个方案。", variant: "body" } },
  { id: "metrics", component: "Row", props: { children: ["saving", "speed"], gap: "l", wrap: true } },
  { id: "saving", component: "Stat", props: { value: "18%", label: "预计节省", tone: "primary" } },
  { id: "speed", component: "Stat", props: { value: "2.4 秒", label: "平均响应", tone: "secondary" } },
  { id: "options", component: "Section", props: { title: "推荐方案", subtitle: "综合得分最高", children: ["recommended", "tag"] } },
  { id: "recommended", component: "Card", props: { title: "方案 B · 平衡型", variant: "outlined", children: ["why"] } },
  { id: "why", component: "Text", props: { text: "部署较快，后续维护成本适中。", variant: "body" } },
  { id: "tag", component: "Chip", props: { label: "适合当前规模", tone: "primary" } },
  { id: "table", component: "DataTable", props: {
    caption: "方案指标", columns: ["方案", "月费用", "响应时间"],
    rows: [["A", "1200", "3.1"], ["B", "980", "2.4"], ["C", "760", "4.0"]],
  } },
];

const formComponents: A2uiComponentDef[] = [
  { id: "root", component: "Column", props: { children: ["intro", "fields", "button"] } },
  { id: "intro", component: "Text", props: { text: "选择接收信息的频率，并填写项目名称。", variant: "body" } },
  { id: "fields", component: "Card", props: { title: "项目偏好", variant: "outlined", children: ["name", "period"] } },
  { id: "name", component: "TextField", props: { label: "项目名称", placeholder: "输入名称", required: true } },
  { id: "period", component: "TextField", props: { label: "每周更新次数", inputType: "number", placeholder: "例如 2" } },
  { id: "button", component: "Button", props: { label: "保存偏好", variant: "primary" } },
];

/* 电商选品：与用户实测样本同形（多条并列、字段多、无图或有图），
 * 用来判断「实体条目」形制是否比 Card + 散文更像一个被设计过的列表。 */
const entityComponents: A2uiComponentDef[] = [
  { id: "root", component: "Column", props: { children: ["intro", "section"] } },
  { id: "intro", component: "Text", props: {
    text: "按近期跨境平台销量、增速与利润数据整理；价格带为公开零售价区间，非供货价。",
    variant: "body",
  } },
  { id: "section", component: "Section", props: {
    title: "销量已验证的热卖单品", subtitle: "4 款 · 来源均为公开页面核查", children: ["grid"],
  } },
  { id: "grid", component: "Row", props: { children: ["item1", "item2", "item3", "item4"], gap: "m", wrap: true } },
  { id: "item1", component: "EntityItem", props: {
    title: "智能猫砂盆（自动铲屎 / 自动封袋）",
    subtitle: "美国多猫家庭的免铲屎刚需，客单价高、复购耗材可持续",
    image: "https://images.unsplash.com/photo-1514888286974-6c03e2ca1dba?w=480&q=60",
    imageAlt: "示例配图：猫",
    attributes: [
      ["平台", "TikTok Shop / 亚马逊"],
      ["价格带", "$300–500"],
      ["热度", "Meowant 单月 GMV 95.23 万美元"],
      ["起订量", "需登录查看"],
    ],
    source: "来源：公开商品页",
    children: ["item1link"],
  } },
  { id: "item1link", component: "Link", props: { label: "来源与数据", href: "https://example.com/cat-litter", icon: "external-link" } },
  { id: "item2", component: "EntityItem", props: {
    title: "宠物车载垫 / 汽车后座保护垫",
    subtitle: "高净值养狗人 + 高价车内饰的交集，重售后与实测内容",
    attributes: [
      ["平台", "TikTok Shop / 独立站"],
      ["价格带", "$99–150"],
      ["热度", "Ruff Liners 年销 310 万美元"],
      ["毛利", "综合约 73%"],
    ],
    source: "来源：公开商品页",
    children: ["item2link"],
  } },
  { id: "item2link", component: "Link", props: { label: "来源与数据", href: "https://example.com/car-mat", icon: "external-link" } },
  { id: "item3", component: "EntityItem", props: {
    title: "可重复使用 / 高颜值尿垫（地毯式）",
    subtitle: "把尿垫做成家居陈设，靠审美溢价跳出价格战",
    attributes: [["平台", "独立站 / 亚马逊"], ["价格带", "$32"], ["热度", "两年增长约 224%"]],
    source: "来源：公开商品页",
    children: ["item3link"],
  } },
  { id: "item3link", component: "Link", props: { label: "来源与数据", href: "https://example.com/pad", icon: "external-link" } },
  { id: "item4", component: "EntityItem", props: {
    title: "宠物除毛清洁（脱毛扫帚 / 除毛刷）",
    subtitle: "掉毛焦虑驱动的重复购买型清洁品，内容极易演示",
    attributes: [["平台", "TikTok Shop"], ["价格带", "$10–30"], ["热度", "品类单月 35 万美元"]],
    source: "来源：公开商品页",
    children: ["item4link"],
  } },
  { id: "item4link", component: "Link", props: { label: "来源与数据", href: "https://example.com/brush", icon: "external-link" } },
];

const params = new URLSearchParams(window.location.search);
useThemeStore.getState().setA2uiThemeMode(params.has("app") ? "app" : "content");
const dark = params.has("dark");
document.documentElement.classList.toggle("dark", dark);
const appTheme = params.get("appTheme");
if (appTheme === "cyberpunk" || appTheme === "glass") document.documentElement.dataset.theme = appTheme;
const chosenTheme = params.get("theme");
const themes = chosenTheme && ["neutral", "editorial", "technical", "playful"].includes(chosenTheme)
  ? [chosenTheme] : ["neutral", "editorial", "technical", "playful"];
const requestedScenario = params.get("scenario");
const scenario =
  requestedScenario === "compare" ? "compare"
  : requestedScenario === "form" ? "form"
  : requestedScenario === "entity" ? "entity"
  : "news";
const scenarioComponents =
  scenario === "compare" ? comparisonComponents
  : scenario === "form" ? formComponents
  : scenario === "entity" ? entityComponents
  : components;
const scenarioTitle =
  scenario === "compare" ? "方案对比 · 主题样本"
  : scenario === "form" ? "设置偏好 · 主题样本"
  : scenario === "entity" ? "宠物用品跨境选品清单"
  : "新闻速览 · 2026年10月1日";
const root = document.getElementById("root");
if (root) {
  root.style.cssText = "padding:24px;background:var(--ink-background);min-height:100vh";
  createRoot(root).render(
    <main style={{ maxWidth: themes.length === 1 ? 1040 : 1900, margin: "auto" }}>
      <h1 style={{ fontSize: 18, color: "var(--ink-on-surface)", marginBottom: 18 }}>A2UI 同内容主题对照 · {dark ? "暗色" : "浅色"}</h1>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 580px), 1fr))", gap: 20 }}>
        {themes.map((themeId) => {
          const snapshot: A2uiSurfaceSnapshot = {
            surfaceId: `theme-preview-${themeId}`,
            revision: 1,
            title: scenarioTitle,
            summary: "固定测试内容，仅用于观察不同主题配方的排版和色彩。",
            themeId,
            components: scenarioComponents,
            dataModel: {},
          };
          return <div key={themeId}>
            <p style={{ color: "var(--ink-on-surface)", fontSize: 13, marginBottom: 8 }}>{themeId}</p>
            <A2uiSurfaceCard snapshot={snapshot} />
          </div>;
        })}
      </div>
    </main>,
  );
}
