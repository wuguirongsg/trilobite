import type { InkStaticBlockPlugin } from "@inknote/plugin-sdk";
import { ChartBlock, DEFAULT_CHART_CONFIG, parseChartConfig, sanitizeChartConfig } from "./ChartBlock";

/* eslint-disable @typescript-eslint/no-explicit-any */

const BLOCK_TYPE = "chart";

const AGENT_NOTE_FORMAT_PROMPT = [
  "**数据可视化图表 (Recharts Chart Block)**",
  "- 【适用场景】用于常规数据可视化展示（折线图、柱状图、饼图、面积图）。",
  "- 【图表能力分流规则（重要）】",
  "  1. 基础可交互数据图表（折线图/柱状图/饼图/面积图，数据点 < 100 行） → **优先使用 ```chart 代码围栏**。此格式渲染为交互式控件，允许用户在前端界面中编辑数据表格和图表样式；",
  "  2. 复杂科学统计图（如热力图 Heatmap、相关性矩阵、分布直方图 Histogram、箱线图 Boxplot、散点回归线）或大批量数据（> 100 行） → **使用 python_repl / Matplotlib** 绘制为静态图片文件，再用 Markdown 图片格式插入笔记；",
  "  3. 逻辑流程图 / 系统架构图 / 时序图 → **使用 ```mermaid 或 ```d2 围栏**。",
  "- 【格式规范】```chart 围栏内部必须只包含合法的 JSON 字符串，包含 type (\"line\"|\"bar\"|\"area\"|\"pie\")、title、xAxis、series 与 data 数组。",
  "示例：",
  "````",
  "```chart",
  "{",
  '  "type": "bar",',
  '  "title": "季度营收与支出对比",',
  '  "xAxis": "quarter",',
  '  "series": [',
  '    { "key": "revenue", "name": "营收 (万元)", "color": "#10b981" },',
  '    { "key": "expense", "name": "支出 (万元)", "color": "#ef4444" }',
  "  ],",
  '  "data": [',
  '    { "quarter": "Q1", "revenue": 120, "expense": 80 },',
  '    { "quarter": "Q2", "revenue": 150, "expense": 95 },',
  '    { "quarter": "Q3", "revenue": 180, "expense": 110 }',
  "  ]',",
  "}",
  "```",
  "````",
].join("\n");

const chartPlugin: InkStaticBlockPlugin = {
  manifest: {
    id: "inknote.chart",
    blockType: BLOCK_TYPE,
    name: "Chart",
    version: "0.1.0",
    apiVersion: "0.1",
    kind: "static-block",
    main: "index.js",
    source: "bundled",
    defaultEnabled: true,
    description: "Recharts-based interactive data visualization block (Line, Bar, Pie, Area).",
  },
  blockSpec: ChartBlock,
  agentPrompt: {
    noteFormat: AGENT_NOTE_FORMAT_PROMPT,
  },
  slashItems: ({ editor, tr }) => {
    const title = (tr as any)("slash_menu.chart_title") || "图表";
    const hint = (tr as any)("slash_menu.chart_hint") || "插入交互式数据可视化图表 (折线图/柱状图/饼图/面积图)";
    const mediaGroup = (tr as any)("slash_menu.group_data") || (tr as any)("slash_menu.group_media") || "数据";

    return [
      {
        title,
        onItemClick: () => {
          const block = editor.getTextCursorPosition().block;
          editor.replaceBlocks([block], [
            {
              type: BLOCK_TYPE,
              props: { data: JSON.stringify(DEFAULT_CHART_CONFIG, null, 2) },
            },
          ]);
        },
        aliases: ["chart", "/chart", "line", "bar", "pie", "area", "图表", "折线图", "柱状图", "饼图", "数据分析", "可视化"],
        group: mediaGroup,
        icon: <span className="text-base">📈</span>,
        hint,
      },
    ];
  },
  codeFence: ({ lang, code }) => {
    if (lang !== BLOCK_TYPE) return null;
    const config = parseChartConfig(code);
    return { type: BLOCK_TYPE, props: { data: JSON.stringify(sanitizeChartConfig(config), null, 2) } };
  },
  agentFence: ({ lang, code }) => {
    if (lang !== BLOCK_TYPE) return null;
    const config = parseChartConfig(code);
    return { type: BLOCK_TYPE, props: { data: JSON.stringify(sanitizeChartConfig(config), null, 2) }, content: [], children: [] };
  },
  serializeMarkdown: (block) => {
    if (block?.type !== BLOCK_TYPE) return null;
    const dataStr = block.props?.data || JSON.stringify(DEFAULT_CHART_CONFIG, null, 2);
    return `\`\`\`chart\n${dataStr}\n\`\`\``;
  },
  renderSnapshotHtml: async (block) => {
    const config = parseChartConfig(block.props?.data || "");
    const title = config.title || "数据可视化图表";
    const seriesNames = config.series.map((s) => s.name || s.key).join(", ");

    return [
      `<div class="chart-snapshot" style="border:1px solid #cbd5e1;border-radius:8px;padding:16px;background:#f8fafc;color:#334155;font-size:13px;margin:12px 0;">`,
      `  <div style="font-weight:600;font-size:14px;margin-bottom:8px;">📊 ${title} (${config.type.toUpperCase()})</div>`,
      `  <div style="color:#64748b;font-size:12px;">X 轴: ${config.xAxis} · 指标系列: ${seriesNames || "默认系列"} · 共 ${config.data.length} 数据点</div>`,
      `</div>`,
    ].join("\n");
  },
  toSearchText: (block) => {
    const config = parseChartConfig(block.props?.data || "");
    const title = config.title || "";
    const seriesNames = config.series.map((s) => `${s.name} ${s.key}`).join(" ");
    return `chart ${title} ${config.xAxis} ${seriesNames}`.trim();
  },
};

export default chartPlugin;
export { ChartBlock };
