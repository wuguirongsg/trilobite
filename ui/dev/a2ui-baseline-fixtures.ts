/** R0 固定基线样本：新闻 / 任务决策 / 实体目录 / 对比·表单。
 *
 * 用途：只读留档。四类样本各自固定同一份输入，供「宽 × 窄 × 浅 × 暗」现状截图、
 * 隔离 Themes 候选截图，以及后续 R2/R3/R4 切片的回归对照使用。
 *
 * 边界：本文件只在开发期被 `a2ui-baseline.html` 加载，不在 `vite build` 的
 * rollupOptions.input 中，不进入生产构建；不改 A2UI catalog 或 JSON 契约。
 */
import type { A2uiComponentDef, A2uiSurfaceSnapshot } from "../src/components/a2ui/types";
import { trialSnapshot } from "./a2ui-radix-fixture";

// 渲染器的 safeWebUrl 闸门拒绝本机 IP / 无点域名，本地文件无法穿过；基线样本统一用
// 公网占位图（picsum.photos，公开服务），只为固定版面，不主张是真实报道配图。
const newsImage = "https://picsum.photos/seed/a2ui-baseline-news/640/360";
const newsImageSmall = "https://picsum.photos/seed/a2ui-baseline-news-2/320/180";
const entityImage = "https://picsum.photos/seed/a2ui-baseline-entity/320/320";

/** 新闻（editorial）：1 条头条 + 2 个栏目共 7 条次要报道。 */
const newsComponents: A2uiComponentDef[] = [
  { id: "root", component: "Column", props: { children: ["lead", "world", "biz"] } },
  { id: "lead", component: "NewsItem", props: {
    headline: "白宫发布 AI 安全协议框架，多家厂商签署自愿承诺",
    summary: "框架要求对高风险模型做上线前评估与事件上报；参与厂商称将在下一季度公布执行细节。",
    source: "示例通讯社", url: "https://example.com/news/ai-safety-framework",
    imageUrl: newsImage, imageAlt: "AI 安全协议框架示意", category: "科技",
    time: "2026-10-05 18:00", prominence: "lead",
  } },
  { id: "world", component: "Section", props: {
    title: "国际", subtitle: "4 条", variant: "editorial", children: ["worldList"],
  } },
  { id: "worldList", component: "List", props: { children: ["w1", "w2", "w3", "w4"] } },
  { id: "w1", component: "NewsItem", props: {
    headline: "欧盟就数据中心能耗披露规则达成初步一致",
    summary: "新规拟要求大型数据中心按季度披露用电与水资源消耗，2027 年起分阶段生效。",
    source: "示例日报", url: "https://example.com/news/eu-datacenter", category: "国际", time: "2026-10-05 15:20",
  } },
  { id: "w2", component: "NewsItem", props: {
    headline: "多国央行维持利率不变，关注通胀回落路径",
    summary: "会议纪要显示决策者认为通胀仍高于目标，但下行趋势为后续调整留出空间。",
    source: "示例财经", url: "https://example.com/news/rates-hold", imageUrl: newsImageSmall,
    imageAlt: "央行利率决议示意图", category: "国际", time: "2026-10-05 13:05",
  } },
  { id: "w3", component: "NewsItem", props: {
    headline: "跨境数据流动试点扩容，新增三个行业",
    summary: "试点允许在合规前提下先行开放数据出境通道，覆盖金融、医疗与汽车。",
    source: "示例观察", url: "https://example.com/news/data-pilot", category: "国际", time: "2026-10-05 11:40",
  } },
  { id: "w4", component: "NewsItem", props: {
    headline: "极端天气影响港口运营，部分航线延误",
    summary: "连续强降雨导致装卸效率下降，多家航运公司发布延误通知。",
    source: "示例晚报", url: "https://example.com/news/port-delay", category: "国际",
  } },
  { id: "biz", component: "Section", props: {
    title: "商业", subtitle: "3 条", variant: "editorial", children: ["bizList"],
  } },
  { id: "bizList", component: "List", props: { children: ["b1", "b2", "b3"] } },
  { id: "b1", component: "NewsItem", props: {
    headline: "芯片代工厂上调资本开支，聚焦先进制程",
    summary: "公司表示需求能见度提升至明年下半年，将优先扩充关键制程产能。",
    source: "示例科技", url: "https://example.com/news/fab-capex", category: "商业", time: "2026-10-05 10:15",
  } },
  { id: "b2", component: "NewsItem", props: {
    headline: "云服务商发布季度业绩，企业订阅增长",
    summary: "企业级订阅收入同比增长，管理层称续费率保持在较高水平。",
    source: "示例财经", url: "https://example.com/news/cloud-earnings", category: "商业", time: "2026-10-05 09:30",
  } },
  { id: "b3", component: "NewsItem", props: {
    headline: "新能源车企公布交付量，环比小幅回升",
    summary: "交付量环比回升但同比承压，公司维持全年目标不变。",
    source: "示例汽车", url: "https://example.com/news/ev-delivery", category: "商业",
  } },
];

/** 实体目录（premium）：3 条带属性与出处的候选实体。 */
const entityComponents: A2uiComponentDef[] = [
  { id: "root", component: "Column", props: { children: ["entities"] } },
  { id: "entities", component: "Section", props: {
    title: "候选实体", subtitle: "3 条 · 公开来源", variant: "plain", children: ["entityRow"],
  } },
  { id: "entityRow", component: "Row", props: { children: ["e1", "e2", "e3"], gap: "m", wrap: true } },
  { id: "e1", component: "EntityItem", props: {
    title: "智能猫砂盆（自动铲屎 / 自动封袋）", subtitle: "多猫家庭免铲屎，客单价高、耗材复购可持续",
    image: entityImage, imageAlt: "智能猫砂盆缩略图",
    attributes: [["平台", "TikTok Shop / 亚马逊"], ["价格带", "$300–500"], ["起订量", "需登录查看"]],
    source: "来源：公开商品页", children: ["el1"],
  } },
  { id: "el1", component: "Link", props: { label: "查看详情", href: "https://example.com/item/litter-box" } },
  { id: "e2", component: "EntityItem", props: {
    title: "便携榨汁杯（USB 充电）", subtitle: "轻小件、易物流，适合短视频带货",
    image: entityImage, imageAlt: "便携榨汁杯缩略图",
    attributes: [["平台", "TikTok Shop"], ["价格带", "$12–20"], ["起订量", "未标注"]],
    source: "来源：公开商品页", children: ["el2"],
  } },
  { id: "el2", component: "Link", props: { label: "查看详情", href: "https://example.com/item/blender" } },
  { id: "e3", component: "EntityItem", props: {
    title: "桌面空气净化器（小型）", subtitle: "小空间刚需，滤芯耗材形成复购",
    image: entityImage, imageAlt: "桌面空气净化器缩略图",
    attributes: [["平台", "亚马逊"], ["价格带", "$40–70"], ["起订量", "需登录查看"]],
    source: "来源：公开商品页", children: ["el3"],
  } },
  { id: "el3", component: "Link", props: { label: "查看详情", href: "https://example.com/item/purifier" } },
];

/** 任务总览与决策（R4 场景模板）：顶部摘要 → 优先事项 → 完整清单 → 行动区。
 *  只组合目录内既有组件（Stat/Row/Section/Chip/DataTable/ChoiceGroup），不引入新组件。 */
const taskOverviewComponents: A2uiComponentDef[] = [
  { id: "root", component: "Column", props: { children: ["summary", "priority", "list", "action"], gap: "l" } },
  { id: "summary", component: "Row", props: { children: ["s1", "s2", "s3", "s4"], gap: "m", wrap: true } },
  { id: "s1", component: "Stat", props: { value: "12", label: "待办任务", hint: "本迭代" } },
  { id: "s2", component: "Stat", props: { value: "3", label: "P0", hint: "本周必须完成", tone: "error" } },
  { id: "s3", component: "Stat", props: { value: "1", label: "已逾期", hint: "截至 10-06" } },
  { id: "s4", component: "Stat", props: { value: "2", label: "本周到期", hint: "10-06 ~ 10-12" } },
  { id: "priority", component: "Section", props: {
    title: "优先处理", subtitle: "3 条", variant: "plain", children: ["priorityRow"],
  } },
  { id: "priorityRow", component: "Row", props: { children: ["p1", "p2", "p3"], gap: "s", wrap: true } },
  { id: "p1", component: "Chip", props: { label: "P0 · 修复登录超时", tone: "error" } },
  { id: "p2", component: "Chip", props: { label: "P0 · 补齐 R0 候选截图", tone: "error" } },
  { id: "p3", component: "Chip", props: { label: "P1 · R2 图标视觉验收", tone: "primary" } },
  { id: "list", component: "Section", props: {
    title: "全部任务", subtitle: "12 条 · 按截止排序", variant: "plain", children: ["tbl"],
  } },
  { id: "tbl", component: "DataTable", props: {
    caption: "共 12 条 · 此处示例 4 条",
    columns: ["任务", "状态", "优先级", "截止"],
    rows: [
      ["修复登录超时", "进行中", "P0", "10-06"],
      ["补齐 R0 候选截图", "待排期", "P0", "10-07"],
      ["R2 图标视觉验收", "待验收", "P1", "10-09"],
      ["整理过期需求", "待排期", "P2", "未标注"],
    ],
  } },
  { id: "action", component: "ChoiceGroup", props: {
    label: "接下来怎么推进？", options: ["按优先级接着做", "先清掉 3 条 P0", "重新排期"],
    mode: "single", action: { name: "choose_next" },
  } },
];

const comparisonComponents: A2uiComponentDef[] = [
  { id: "root", component: "Column", props: { children: ["stats", "tableSection", "choiceSection"] } },
  { id: "stats", component: "Row", props: { children: ["s1", "s2", "s3"], gap: "l", wrap: true } },
  { id: "s1", component: "Stat", props: { value: "3", label: "候选方案", hint: "本轮评估" } },
  { id: "s2", component: "Stat", props: { value: "$1.2k", label: "月成本最低", hint: "方案 A（口径：示例）" } },
  { id: "s3", component: "Stat", props: { value: "42 ms", label: "最低延迟", hint: "方案 C", tone: "primary" } },
  { id: "tableSection", component: "Section", props: {
    title: "方案对比", subtitle: "成本 / 延迟 / 运维", variant: "plain", children: ["tbl"],
  } },
  { id: "tbl", component: "DataTable", props: {
    caption: "数值为示例口径，用于固定对比样本",
    columns: ["方案", "月成本", "延迟", "运维复杂度", "适用场景"],
    rows: [
      ["方案 A", "$1.2k", "68 ms", "低", "小流量、快速上线"],
      ["方案 B", "$2.4k", "52 ms", "中", "均衡读写、可扩展"],
      ["方案 C", "$3.8k", "42 ms", "高", "低延迟、高并发"],
    ],
  } },
  { id: "choiceSection", component: "Section", props: {
    title: "选择部署方案", subtitle: "单选，点一项即提交", variant: "plain", children: ["cg"],
  } },
  { id: "cg", component: "ChoiceGroup", props: {
    label: "在这三个方案里选一个", options: ["方案 A", "方案 B", "方案 C"],
    mode: "single", action: { name: "choose_deploy_plan" },
  } },
];

export const baselineNews: A2uiSurfaceSnapshot = {
  surfaceId: "baseline-news", revision: 1, themeId: "editorial",
  title: "今日要闻", summary: "固定新闻样本：1 条头条 + 2 个栏目的次要报道。",
  components: newsComponents, dataModel: {},
};

export const baselineTask: A2uiSurfaceSnapshot = {
  ...trialSnapshot, surfaceId: "baseline-task",
  summary: "固定任务决策样本：8 行任务、6 个单选下一步、3 个多选关注点。",
};

export const baselineEntity: A2uiSurfaceSnapshot = {
  surfaceId: "baseline-entity", revision: 1, themeId: "premium",
  title: "候选实体", summary: "固定实体目录样本：3 条带属性与出处的候选实体。",
  components: entityComponents, dataModel: {},
};

export const baselineComparison: A2uiSurfaceSnapshot = {
  surfaceId: "baseline-comparison", revision: 1, themeId: "serious",
  title: "方案对比与选择", summary: "固定对比·表单样本：3 个方案的数据表 + 一组单选。",
  components: comparisonComponents, dataModel: {},
};

export const baselineTaskOverview: A2uiSurfaceSnapshot = {
  surfaceId: "baseline-task-overview", revision: 1, themeId: "neutral",
  title: "任务总览", summary: "R4 场景模板样本：摘要 → 优先事项 → 完整清单 → 行动区。",
  components: taskOverviewComponents, dataModel: {},
};

export const baselineSamples: Record<string, A2uiSurfaceSnapshot> = {
  news: baselineNews,
  task: baselineTask,
  entity: baselineEntity,
  comparison: baselineComparison,
  overview: baselineTaskOverview,
};

export const baselineSampleKeys = Object.keys(baselineSamples);
