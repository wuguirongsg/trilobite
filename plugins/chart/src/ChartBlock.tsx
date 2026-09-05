import { createReactBlockSpec } from "@blocknote/react";
import {
  lazy,
  Suspense,
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";

export interface ChartSeries {
  key: string;
  name: string;
  color?: string;
  /** 仅在 type === "composed" 时有效，指定该系列的子图类型 */
  seriesType?: "line" | "bar" | "area";
}

export type ChartType = "line" | "bar" | "pie" | "area" | "radar" | "scatter" | "composed" | "radialBar";

export interface ChartConfig {
  type: ChartType;
  title?: string;
  xAxis: string;
  series: ChartSeries[];
  data: Array<Record<string, any>>;
  options?: {
    stacked?: boolean;
    showGrid?: boolean;
    showLegend?: boolean;
    innerRadius?: number; // 饼图内圆半径（donut）
  };
}

export const DEFAULT_PRESET_COLORS = [
  "#3b82f6", // Blue
  "#10b981", // Emerald
  "#f59e0b", // Amber
  "#ef4444", // Red
  "#8b5cf6", // Purple
  "#ec4899", // Pink
  "#06b6d4", // Cyan
  "#84cc16", // Lime
  "#f97316", // Orange
];

export const CHART_TYPE_LABELS: Record<ChartType, string> = {
  line: "折线图 (Line)",
  bar: "柱状图 (Bar)",
  area: "面积图 (Area)",
  pie: "饼图 (Pie)",
  radar: "雷达图 (Radar)",
  scatter: "散点图 (Scatter)",
  composed: "组合图 (Composed)",
  radialBar: "径向柱图 (RadialBar)",
};

export const CHART_TYPE_HINTS: Partial<Record<ChartType, string>> = {
  pie: "饼图以 X 轴字段作为分类，每个系列对应一组值（多系列时显示多个同心圆）",
  radar: "雷达图以 X 轴字段作为维度名，多系列可在同一雷达图中对比",
  scatter: "散点图以 X 轴字段的数值作为横轴，每个系列的数值作为纵轴",
  composed: "组合图可为每个系列单独选择 line / bar / area 子类型",
  radialBar: "径向柱图以 X 轴字段作为分类，第一个系列的数值作为长度",
};

export const DEFAULT_CHART_CONFIG: ChartConfig = {
  type: "line",
  title: "月度数据分析趋势",
  xAxis: "month",
  series: [
    { key: "sales", name: "销量", color: "#3b82f6" },
    { key: "revenue", name: "营收 (元)", color: "#10b981" },
  ],
  data: [
    { month: "一月", sales: 120, revenue: 12000 },
    { month: "二月", sales: 200, revenue: 18000 },
    { month: "三月", sales: 150, revenue: 15000 },
    { month: "四月", sales: 280, revenue: 25000 },
    { month: "五月", sales: 220, revenue: 21000 },
  ],
  options: {
    showGrid: true,
    showLegend: true,
    stacked: false,
  },
};

/** 各图表类型的默认示例数据 */
export const DEFAULT_CONFIGS: Record<ChartType, ChartConfig> = {
  line: DEFAULT_CHART_CONFIG,
  bar: { ...DEFAULT_CHART_CONFIG, type: "bar" },
  area: { ...DEFAULT_CHART_CONFIG, type: "area" },
  pie: {
    type: "pie",
    title: "各品类销售占比",
    xAxis: "category",
    series: [
      { key: "value", name: "销售额", color: "#3b82f6" },
    ],
    data: [
      { category: "电子产品", value: 4200 },
      { category: "服装", value: 3800 },
      { category: "食品", value: 2100 },
      { category: "图书", value: 1500 },
      { category: "家居", value: 2900 },
    ],
    options: { showLegend: true, showGrid: false },
  },
  radar: {
    type: "radar",
    title: "技能雷达图",
    xAxis: "skill",
    series: [
      { key: "alice", name: "Alice", color: "#3b82f6" },
      { key: "bob", name: "Bob", color: "#10b981" },
    ],
    data: [
      { skill: "数学", alice: 120, bob: 110 },
      { skill: "语文", alice: 98, bob: 130 },
      { skill: "英语", alice: 86, bob: 130 },
      { skill: "物理", alice: 99, bob: 100 },
      { skill: "化学", alice: 85, bob: 90 },
      { skill: "历史", alice: 65, bob: 85 },
    ],
    options: { showLegend: true, showGrid: true },
  },
  scatter: {
    type: "scatter",
    title: "身高体重分布",
    xAxis: "height",
    series: [
      { key: "weight", name: "体重 (kg)", color: "#3b82f6" },
    ],
    data: [
      { height: 160, weight: 55 },
      { height: 165, weight: 60 },
      { height: 170, weight: 65 },
      { height: 175, weight: 70 },
      { height: 180, weight: 75 },
      { height: 155, weight: 50 },
      { height: 185, weight: 80 },
      { height: 172, weight: 68 },
    ],
    options: { showLegend: true, showGrid: true },
  },
  composed: {
    type: "composed",
    title: "销量与增长率组合",
    xAxis: "month",
    series: [
      { key: "sales", name: "销量", color: "#3b82f6", seriesType: "bar" },
      { key: "growth", name: "增长率 (%)", color: "#10b981", seriesType: "line" },
    ],
    data: [
      { month: "一月", sales: 120, growth: 0 },
      { month: "二月", sales: 200, growth: 66 },
      { month: "三月", sales: 150, growth: -25 },
      { month: "四月", sales: 280, growth: 86 },
      { month: "五月", sales: 220, growth: -21 },
    ],
    options: { showGrid: true, showLegend: true },
  },
  radialBar: {
    type: "radialBar",
    title: "各部门完成率",
    xAxis: "department",
    series: [
      { key: "completion", name: "完成率 (%)", color: "#3b82f6" },
    ],
    data: [
      { department: "研发部", completion: 88 },
      { department: "销售部", completion: 92 },
      { department: "市场部", completion: 76 },
      { department: "运营部", completion: 85 },
      { department: "客服部", completion: 95 },
    ],
    options: { showLegend: true },
  },
};

export function parseChartConfig(jsonStr: string): ChartConfig {
  if (!jsonStr.trim()) return DEFAULT_CHART_CONFIG;
  try {
    const parsed = JSON.parse(jsonStr);
    if (!parsed || typeof parsed !== "object") return DEFAULT_CHART_CONFIG;
    const validTypes: ChartType[] = ["line", "bar", "pie", "area", "radar", "scatter", "composed", "radialBar"];
    return {
      type: validTypes.includes(parsed.type) ? parsed.type : "line",
      title: typeof parsed.title === "string" ? parsed.title : "",
      xAxis: typeof parsed.xAxis === "string" ? parsed.xAxis : "category",
      series: Array.isArray(parsed.series) ? parsed.series : [],
      data: Array.isArray(parsed.data) ? parsed.data : [],
      options: {
        showGrid: parsed.options?.showGrid !== false,
        showLegend: parsed.options?.showLegend !== false,
        stacked: Boolean(parsed.options?.stacked),
        innerRadius: typeof parsed.options?.innerRadius === "number" ? parsed.options.innerRadius : 0,
      },
    };
  } catch {
    return DEFAULT_CHART_CONFIG;
  }
}

export function sanitizeChartConfig(config: ChartConfig): ChartConfig {
  const validTypes: ChartType[] = ["line", "bar", "pie", "area", "radar", "scatter", "composed", "radialBar"];
  return {
    type: validTypes.includes(config.type) ? config.type : "line",
    title: config.title || "",
    xAxis: config.xAxis || "category",
    series: (config.series || []).map((s: ChartSeries, idx: number) => ({
      key: s.key || `key_${idx}`,
      name: s.name || s.key || `系列 ${idx + 1}`,
      color: s.color || DEFAULT_PRESET_COLORS[idx % DEFAULT_PRESET_COLORS.length],
      seriesType: s.seriesType,
    })),
    data: (config.data || []).map((row: Record<string, any>) => ({ ...row })),
    options: {
      showGrid: config.options?.showGrid !== false,
      showLegend: config.options?.showLegend !== false,
      stacked: Boolean(config.options?.stacked),
      innerRadius: config.options?.innerRadius ?? 0,
    },
  };
}

// ─── 图表渲染核心（懒加载 recharts）─────────────────────────────────────────
const LazyChartContainer = lazy(() =>
  import("recharts").then((mod) => ({
    default: ({ config, maskId }: { config: ChartConfig; maskId: string }) => {
      const {
        ResponsiveContainer,
        BarChart, Bar,
        AreaChart, Area,
        LineChart, Line,
        PieChart, Pie, Cell,
        ComposedChart,
        ScatterChart, Scatter,
        RadarChart, Radar, PolarGrid, PolarAngleAxis, PolarRadiusAxis,
        RadialBarChart, RadialBar,
        CartesianGrid, XAxis, YAxis, ZAxis,
        Tooltip, Legend,
      } = mod;

      const { type, xAxis, series, data, options } = config;
      const gridColor = "rgba(148, 163, 184, 0.18)";
      const textColor = "currentColor";

      const tooltipStyle = {
        contentStyle: {
          backgroundColor: "rgba(15, 23, 42, 0.90)",
          borderColor: "rgba(255,255,255,0.12)",
          borderRadius: "8px",
          color: "#fff",
          fontSize: "12px",
          boxShadow: "0 4px 16px rgba(0,0,0,0.3)",
        },
      };
      const legendStyle = { wrapperStyle: { fontSize: "11px", paddingTop: "8px" } };

      // ── 折线图 ──────────────────────────────────────────────────────────
      if (type === "line") {
        return (
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={data} margin={{ top: 10, right: 16, left: 0, bottom: 20 }}>
              {options?.showGrid && <CartesianGrid strokeDasharray="3 3" stroke={gridColor} />}
              <XAxis dataKey={xAxis} stroke={textColor} tick={{ fontSize: 11 }} />
              <YAxis stroke={textColor} tick={{ fontSize: 11 }} />
              <Tooltip {...tooltipStyle} />
              {options?.showLegend && <Legend {...legendStyle} />}
              {series.map((s: ChartSeries, idx: number) => (
                <Line
                  key={s.key}
                  type="monotone"
                  dataKey={s.key}
                  name={s.name}
                  stroke={s.color || DEFAULT_PRESET_COLORS[idx % DEFAULT_PRESET_COLORS.length]}
                  strokeWidth={2}
                  dot={{ r: 3 }}
                  activeDot={{ r: 6 }}
                />
              ))}
            </LineChart>
          </ResponsiveContainer>
        );
      }

      // ── 柱状图 ──────────────────────────────────────────────────────────
      if (type === "bar") {
        return (
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data} margin={{ top: 10, right: 16, left: 0, bottom: 20 }}>
              {options?.showGrid && <CartesianGrid strokeDasharray="3 3" stroke={gridColor} />}
              <XAxis dataKey={xAxis} stroke={textColor} tick={{ fontSize: 11 }} />
              <YAxis stroke={textColor} tick={{ fontSize: 11 }} />
              <Tooltip {...tooltipStyle} />
              {options?.showLegend && <Legend {...legendStyle} />}
              {series.map((s: ChartSeries, idx: number) => (
                <Bar
                  key={s.key}
                  dataKey={s.key}
                  name={s.name}
                  fill={s.color || DEFAULT_PRESET_COLORS[idx % DEFAULT_PRESET_COLORS.length]}
                  stackId={options?.stacked ? "a" : undefined}
                  radius={options?.stacked ? [0, 0, 0, 0] : [4, 4, 0, 0]}
                />
              ))}
            </BarChart>
          </ResponsiveContainer>
        );
      }

      // ── 面积图 ──────────────────────────────────────────────────────────
      if (type === "area") {
        return (
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={data} margin={{ top: 10, right: 16, left: 0, bottom: 20 }}>
              <defs>
                {series.map((s: ChartSeries, idx: number) => {
                  const color = s.color || DEFAULT_PRESET_COLORS[idx % DEFAULT_PRESET_COLORS.length];
                  return (
                    <linearGradient key={s.key} id={`${maskId}-${s.key}`} x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor={color} stopOpacity={0.75} />
                      <stop offset="95%" stopColor={color} stopOpacity={0.05} />
                    </linearGradient>
                  );
                })}
              </defs>
              {options?.showGrid && <CartesianGrid strokeDasharray="3 3" stroke={gridColor} />}
              <XAxis dataKey={xAxis} stroke={textColor} tick={{ fontSize: 11 }} />
              <YAxis stroke={textColor} tick={{ fontSize: 11 }} />
              <Tooltip {...tooltipStyle} />
              {options?.showLegend && <Legend {...legendStyle} />}
              {series.map((s: ChartSeries, idx: number) => {
                const color = s.color || DEFAULT_PRESET_COLORS[idx % DEFAULT_PRESET_COLORS.length];
                return (
                  <Area
                    key={s.key}
                    type="monotone"
                    dataKey={s.key}
                    name={s.name}
                    stroke={color}
                    strokeWidth={2}
                    fillOpacity={1}
                    fill={`url(#${maskId}-${s.key})`}
                    stackId={options?.stacked ? "a" : undefined}
                  />
                );
              })}
            </AreaChart>
          </ResponsiveContainer>
        );
      }

      // ── 饼图（支持多系列 → 多个同心圆）───────────────────────────────────
      if (type === "pie") {
        const innerR = options?.innerRadius ?? 0;
        // 单系列：普通/环形饼图；多系列：嵌套同心圆
        const count = series.length || 1;
        const outerMax = 80;
        const outerMin = 30;
        const step = count > 1 ? (outerMax - outerMin) / (count - 1) : 0;
        return (
          <ResponsiveContainer width="100%" height="100%">
            <PieChart margin={{ top: 10, right: 10, left: 10, bottom: 10 }}>
              <Tooltip {...tooltipStyle} />
              {options?.showLegend && <Legend {...legendStyle} />}
              {(series.length > 0 ? series : [{ key: "value", name: "值", color: DEFAULT_PRESET_COLORS[0] }]).map(
                (s: ChartSeries, idx: number) => {
                  const outerRadius = outerMax - idx * step;
                  const innerRadius = count > 1 ? outerRadius - (outerMax - outerMin) / count - 2 : innerR;
                  return (
                    <Pie
                      key={s.key}
                      data={data}
                      dataKey={s.key}
                      nameKey={xAxis}
                      cx="50%"
                      cy="50%"
                      outerRadius={`${outerRadius}%`}
                      innerRadius={innerRadius > 0 ? `${innerRadius}%` : 0}
                      label={count === 1 ? ({ name, percent }: any) => `${name}: ${(percent * 100).toFixed(0)}%` : false}
                      labelLine={count === 1}
                    >
                      {data.map((_: Record<string, any>, i: number) => (
                        <Cell
                          key={`cell-${i}`}
                          fill={DEFAULT_PRESET_COLORS[i % DEFAULT_PRESET_COLORS.length]}
                          opacity={count > 1 ? 0.7 + idx * 0.1 : 1}
                        />
                      ))}
                    </Pie>
                  );
                }
              )}
            </PieChart>
          </ResponsiveContainer>
        );
      }

      // ── 雷达图 ──────────────────────────────────────────────────────────
      if (type === "radar") {
        return (
          <ResponsiveContainer width="100%" height="100%">
            <RadarChart data={data} margin={{ top: 10, right: 30, left: 30, bottom: 10 }}>
              <PolarGrid stroke={gridColor} />
              <PolarAngleAxis dataKey={xAxis} tick={{ fontSize: 11, fill: "currentColor" }} />
              <PolarRadiusAxis tick={{ fontSize: 10 }} />
              <Tooltip {...tooltipStyle} />
              {options?.showLegend && <Legend {...legendStyle} />}
              {series.map((s: ChartSeries, idx: number) => (
                <Radar
                  key={s.key}
                  name={s.name}
                  dataKey={s.key}
                  stroke={s.color || DEFAULT_PRESET_COLORS[idx % DEFAULT_PRESET_COLORS.length]}
                  fill={s.color || DEFAULT_PRESET_COLORS[idx % DEFAULT_PRESET_COLORS.length]}
                  fillOpacity={0.25}
                  strokeWidth={2}
                />
              ))}
            </RadarChart>
          </ResponsiveContainer>
        );
      }

      // ── 散点图 ──────────────────────────────────────────────────────────
      if (type === "scatter") {
        return (
          <ResponsiveContainer width="100%" height="100%">
            <ScatterChart margin={{ top: 10, right: 16, left: 0, bottom: 20 }}>
              {options?.showGrid && <CartesianGrid strokeDasharray="3 3" stroke={gridColor} />}
              <XAxis dataKey="x" type="number" name={xAxis} stroke={textColor} tick={{ fontSize: 11 }} label={{ value: xAxis, position: "insideBottom", offset: -10, fontSize: 11 }} />
              <YAxis dataKey="y" type="number" stroke={textColor} tick={{ fontSize: 11 }} />
              <ZAxis range={[40, 40]} />
              <Tooltip
                cursor={{ strokeDasharray: "3 3" }}
                {...tooltipStyle}
                formatter={(value: any, name: string) => [value, name]}
              />
              {options?.showLegend && <Legend {...legendStyle} />}
              {series.map((s: ChartSeries, idx: number) => {
                const scatterData = data.map((row: Record<string, any>) => ({
                  x: Number(row[xAxis]) || 0,
                  y: Number(row[s.key]) || 0,
                }));
                return (
                  <Scatter
                    key={s.key}
                    name={s.name}
                    data={scatterData}
                    fill={s.color || DEFAULT_PRESET_COLORS[idx % DEFAULT_PRESET_COLORS.length]}
                    fillOpacity={0.75}
                  />
                );
              })}
            </ScatterChart>
          </ResponsiveContainer>
        );
      }

      // ── 组合图 ──────────────────────────────────────────────────────────
      if (type === "composed") {
        return (
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={data} margin={{ top: 10, right: 16, left: 0, bottom: 20 }}>
              {options?.showGrid && <CartesianGrid strokeDasharray="3 3" stroke={gridColor} />}
              <XAxis dataKey={xAxis} stroke={textColor} tick={{ fontSize: 11 }} />
              <YAxis stroke={textColor} tick={{ fontSize: 11 }} />
              <Tooltip {...tooltipStyle} />
              {options?.showLegend && <Legend {...legendStyle} />}
              {series.map((s: ChartSeries, idx: number) => {
                const color = s.color || DEFAULT_PRESET_COLORS[idx % DEFAULT_PRESET_COLORS.length];
                const sType = s.seriesType || "bar";
                if (sType === "line") {
                  return (
                    <Line
                      key={s.key}
                      type="monotone"
                      dataKey={s.key}
                      name={s.name}
                      stroke={color}
                      strokeWidth={2}
                      dot={{ r: 3 }}
                      activeDot={{ r: 6 }}
                    />
                  );
                }
                if (sType === "area") {
                  return (
                    <Area
                      key={s.key}
                      type="monotone"
                      dataKey={s.key}
                      name={s.name}
                      stroke={color}
                      fill={color}
                      fillOpacity={0.2}
                      strokeWidth={2}
                    />
                  );
                }
                // default: bar
                return (
                  <Bar
                    key={s.key}
                    dataKey={s.key}
                    name={s.name}
                    fill={color}
                    radius={[4, 4, 0, 0]}
                  />
                );
              })}
            </ComposedChart>
          </ResponsiveContainer>
        );
      }

      // ── 径向柱图 ─────────────────────────────────────────────────────────
      if (type === "radialBar") {
        const valueKey = series[0]?.key || "value";
        const radialData = data.map((row: Record<string, any>, i: number) => ({
          name: row[xAxis] ?? `项目 ${i + 1}`,
          value: Number(row[valueKey]) || 0,
          fill: DEFAULT_PRESET_COLORS[i % DEFAULT_PRESET_COLORS.length],
        }));
        return (
          <ResponsiveContainer width="100%" height="100%">
            <RadialBarChart
              data={radialData}
              cx="50%"
              cy="50%"
              innerRadius="20%"
              outerRadius="85%"
              barSize={14}
              margin={{ top: 10, right: 10, left: 10, bottom: 10 }}
            >
              <RadialBar
                label={{ position: "insideStart", fill: "currentColor", fontSize: 11 }}
                background={{ fill: "rgba(148,163,184,0.08)" }}
                dataKey="value"
              />
              <Tooltip {...tooltipStyle} />
              {options?.showLegend && <Legend
                iconSize={10}
                layout="vertical"
                verticalAlign="middle"
                align="right"
                wrapperStyle={{ fontSize: "11px" }}
              />}
            </RadialBarChart>
          </ResponsiveContainer>
        );
      }

      return null;
    },
  }))
);

export function ChartRenderer({ config }: { config: ChartConfig }) {
  const sanitized = useMemo(() => sanitizeChartConfig(config), [config]);
  const { type, series, data } = sanitized;
  const rawId = useId();
  const maskId = useMemo(() => `chart-mask-${rawId.replace(/:/g, "")}`, [rawId]);

  if (!data.length || (type !== "pie" && type !== "radialBar" && !series.length)) {
    return (
      <div className="flex h-48 w-full items-center justify-center rounded-md border border-dashed border-outline-variant/30 text-xs text-on-surface-variant/50">
        图表暂无有效数据或系列配置
      </div>
    );
  }

  return (
    <div className="w-full text-xs text-on-surface">
      <div className="h-72 w-full">
        <Suspense
          fallback={
            <div className="flex h-full w-full items-center justify-center text-xs text-on-surface-variant/40">
              正在加载图表组件…
            </div>
          }
        >
          <LazyChartContainer config={sanitized} maskId={maskId} />
        </Suspense>
      </div>
    </div>
  );
}

// ─── 内联新建列对话框（替代 prompt()）───────────────────────────────────────
function AddColumnDialog({
  onConfirm,
  onCancel,
}: {
  onConfirm: (key: string, name: string) => void;
  onCancel: () => void;
}) {
  const [key, setKey] = useState("");
  const [name, setName] = useState("");
  const keyRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    keyRef.current?.focus();
  }, []);

  const handleSubmit = () => {
    const trimKey = key.trim();
    if (!trimKey) return;
    onConfirm(trimKey, name.trim() || trimKey);
  };

  return (
    <div className="fixed inset-0 z-[999999] flex items-center justify-center" onMouseDown={(e) => e.stopPropagation()}>
      <div className="absolute inset-0 bg-black/50" onClick={onCancel} />
      <div className="relative z-10 w-80 rounded-xl border border-outline-variant/30 bg-surface p-6 shadow-xl space-y-4">
        <div className="text-sm font-semibold text-on-surface">新增数据列</div>
        <div className="space-y-3">
          <div>
            <label className="mb-1 block text-xs font-medium text-on-surface-variant/70">
              字段 Key <span className="text-error">*</span>
              <span className="ml-1 text-[10px] font-normal text-on-surface-variant/40">（字母/数字/下划线）</span>
            </label>
            <input
              ref={keyRef}
              type="text"
              value={key}
              onChange={(e) => {
                const v = e.target.value.replace(/[^a-zA-Z0-9_]/g, "");
                setKey(v);
                if (!name || name === key) setName(v);
              }}
              onKeyDown={(e) => { if (e.key === "Enter") handleSubmit(); if (e.key === "Escape") onCancel(); }}
              placeholder="例如：profit"
              className="w-full rounded border border-outline-variant/30 bg-surface-container-low px-3 py-1.5 text-xs text-on-surface outline-none focus:border-primary/60 focus:ring-1 focus:ring-primary/30"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-on-surface-variant/70">
              显示名称
              <span className="ml-1 text-[10px] font-normal text-on-surface-variant/40">（可留空，默认同 Key）</span>
            </label>
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter") handleSubmit(); if (e.key === "Escape") onCancel(); }}
              placeholder="例如：利润"
              className="w-full rounded border border-outline-variant/30 bg-surface-container-low px-3 py-1.5 text-xs text-on-surface outline-none focus:border-primary/60 focus:ring-1 focus:ring-primary/30"
            />
          </div>
        </div>
        <div className="flex justify-end gap-2 pt-1">
          <button type="button" onClick={onCancel} className="rounded-md border border-outline-variant/40 px-3 py-1.5 text-xs text-on-surface-variant hover:bg-surface-container">取消</button>
          <button type="button" onClick={handleSubmit} disabled={!key.trim()} className="rounded-md bg-primary px-4 py-1.5 text-xs font-medium text-on-primary hover:bg-primary/90 disabled:opacity-50">确认新增</button>
        </div>
      </div>
    </div>
  );
}

// ─── 系列 Key 下拉选择 ───────────────────────────────────────────────────────
function SeriesKeySelect({ value, availableKeys, xAxis, onChange }: { value: string; availableKeys: string[]; xAxis: string; onChange: (key: string) => void }) {
  const candidates = availableKeys.filter((k) => k !== xAxis);
  return (
    <select value={value} onChange={(e) => onChange(e.target.value)} className="w-24 rounded border border-outline-variant/30 bg-surface px-1.5 py-1 text-xs text-on-surface">
      {candidates.map((k) => <option key={k} value={k}>{k}</option>)}
      {!candidates.includes(value) && <option value={value}>{value}</option>}
    </select>
  );
}

/** 全屏弹窗图表编辑器 */
export function ChartFullscreenModal({
  initialConfig,
  onSave,
  onCancel,
}: {
  initialConfig: ChartConfig;
  onSave: (config: ChartConfig) => void;
  onCancel: () => void;
}) {
  const [activeTab, setActiveTab] = useState<"visual" | "json">("visual");
  const [config, setConfig] = useState<ChartConfig>(() => sanitizeChartConfig(initialConfig));
  const [jsonText, setJsonText] = useState(() => JSON.stringify(initialConfig, null, 2));
  const [jsonError, setJsonError] = useState("");
  const [showAddColumn, setShowAddColumn] = useState(false);

  const availableKeys = useMemo(() => {
    const keysSet = new Set<string>();
    if (config.xAxis) keysSet.add(config.xAxis);
    config.data.forEach((row: Record<string, any>) => Object.keys(row).forEach((k) => keysSet.add(k)));
    return Array.from(keysSet);
  }, [config.data, config.xAxis]);

  const handleUpdateConfig = (updater: (prev: ChartConfig) => ChartConfig) => {
    setConfig((prev) => {
      const next = updater(prev);
      setJsonText(JSON.stringify(next, null, 2));
      return next;
    });
  };

  const handleJsonChange = (text: string) => {
    setJsonText(text);
    try {
      const parsed = JSON.parse(text);
      setJsonError("");
      setConfig(sanitizeChartConfig(parsed));
    } catch (e) {
      setJsonError((e as Error).message);
    }
  };

  const handleTypeChange = (newType: ChartType) => {
    // 切换到新图表类型时，如果当前数据为空或类型跨度很大，提示是否加载示例
    handleUpdateConfig((prev) => {
      const preset = DEFAULT_CONFIGS[newType];
      // 如果数据为空，直接用预设；否则仅改类型
      if (!prev.data.length || !prev.series.length) {
        return sanitizeChartConfig(preset);
      }
      const next = { ...prev, type: newType };
      // composed 图：给 series 补充 seriesType 默认值
      if (newType === "composed") {
        next.series = prev.series.map((s, i) => ({
          ...s,
          seriesType: s.seriesType || (i === 0 ? "bar" : "line"),
        }));
      }
      return next;
    });
  };

  const handleLoadPreset = () => {
    const preset = DEFAULT_CONFIGS[config.type];
    handleUpdateConfig(() => sanitizeChartConfig(preset));
  };

  const handleAddSeries = () => {
    const nonXAxisKeys = availableKeys.filter((k) => k !== config.xAxis);
    const unusedKey = nonXAxisKeys.find((k) => !config.series.some((s) => s.key === k)) || `value_${config.series.length + 1}`;
    handleUpdateConfig((prev) => ({
      ...prev,
      series: [...prev.series, {
        key: unusedKey,
        name: unusedKey,
        color: DEFAULT_PRESET_COLORS[prev.series.length % DEFAULT_PRESET_COLORS.length],
        seriesType: prev.type === "composed" ? "bar" : undefined,
      }],
    }));
  };

  const handleRemoveSeries = (index: number) => {
    handleUpdateConfig((prev) => ({ ...prev, series: prev.series.filter((_, i) => i !== index) }));
  };

  const handleAddDataRow = () => {
    handleUpdateConfig((prev) => {
      const newRow: Record<string, any> = {};
      if (prev.xAxis) newRow[prev.xAxis] = `类目 ${prev.data.length + 1}`;
      prev.series.forEach((s) => { newRow[s.key] = Math.floor(Math.random() * 100) + 10; });
      return { ...prev, data: [...prev.data, newRow] };
    });
  };

  const handleRemoveDataRow = (rowIndex: number) => {
    handleUpdateConfig((prev) => ({ ...prev, data: prev.data.filter((_, i) => i !== rowIndex) }));
  };

  const handleCellChange = (rowIndex: number, key: string, rawVal: string) => {
    handleUpdateConfig((prev) => {
      const newData = [...prev.data];
      const numVal = Number(rawVal);
      const val = rawVal.trim() !== "" && !isNaN(numVal) ? numVal : rawVal;
      newData[rowIndex] = { ...newData[rowIndex], [key]: val };
      return { ...prev, data: newData };
    });
  };

  const handleConfirmAddColumn = (colKey: string, colName: string) => {
    setShowAddColumn(false);
    handleUpdateConfig((prev) => ({
      ...prev,
      series: [...prev.series, {
        key: colKey,
        name: colName,
        color: DEFAULT_PRESET_COLORS[prev.series.length % DEFAULT_PRESET_COLORS.length],
        seriesType: prev.type === "composed" ? "bar" : undefined,
      }],
      data: prev.data.map((row) => ({ ...row, [colKey]: row[colKey] ?? 0 })),
    }));
  };

  const handleRemoveColumn = (seriesKey: string) => {
    handleUpdateConfig((prev) => ({
      ...prev,
      series: prev.series.filter((s) => s.key !== seriesKey),
      data: prev.data.map((row) => { const r = { ...row }; delete r[seriesKey]; return r; }),
    }));
  };

  const hint = CHART_TYPE_HINTS[config.type];

  return createPortal(
    <>
      <div
        className="fixed inset-0 z-[99999] flex flex-col bg-surface"
        role="dialog"
        aria-modal="true"
        aria-label="图表编辑器"
        onMouseDown={(e) => e.stopPropagation()}
        onKeyDown={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <header className="flex h-14 shrink-0 items-center justify-between border-b border-outline-variant/20 bg-surface-container px-6">
          <div className="flex items-center gap-3">
            <span className="text-xl">📊</span>
            <div>
              <div className="text-sm font-semibold text-on-surface">
                {config.title ? `图表编辑器 — ${config.title}` : "图表编辑器"}
              </div>
              <div className="text-xs text-on-surface-variant/60">全屏可视化调整配置与数据，实时大屏效果预览</div>
            </div>
          </div>
          <div className="flex items-center gap-3">
            <div className="flex gap-1 rounded-md bg-surface-container-low p-1 text-xs">
              <button type="button" onClick={() => setActiveTab("visual")} className={`rounded px-3 py-1 transition-colors ${activeTab === "visual" ? "bg-surface text-on-surface shadow-sm font-medium" : "text-on-surface-variant/70 hover:text-on-surface"}`}>可视化配置与数据</button>
              <button type="button" onClick={() => setActiveTab("json")} className={`rounded px-3 py-1 transition-colors ${activeTab === "json" ? "bg-surface text-on-surface shadow-sm font-medium" : "text-on-surface-variant/70 hover:text-on-surface"}`}>JSON 源码</button>
            </div>
            <div className="h-4 w-px bg-outline-variant/30" />
            <button type="button" onClick={onCancel} className="rounded-md border border-outline-variant/40 px-3.5 py-1.5 text-xs text-on-surface-variant hover:bg-surface-container-high">取消</button>
            <button type="button" onClick={() => onSave(config)} disabled={Boolean(activeTab === "json" && jsonError)} className="rounded-md bg-primary px-4 py-1.5 text-xs font-medium text-on-primary hover:bg-primary/90 disabled:opacity-50">保存图表</button>
          </div>
        </header>

        {/* Body */}
        <div className="relative min-h-0 flex-1 overflow-hidden">
          {activeTab === "visual" ? (
            <div className="flex h-full w-full">
              {/* 左侧配置面板 */}
              <div className="w-[500px] shrink-0 border-r border-outline-variant/20 bg-surface-container/20 p-5 overflow-y-auto space-y-5 text-xs">

                {/* 1. 图表基本样式 */}
                <div className="space-y-3">
                  <div className="text-xs font-semibold text-on-surface border-b border-outline-variant/15 pb-1">1. 图表基本样式</div>

                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className="mb-1 block font-medium text-on-surface-variant/70">图表类型</label>
                      <select
                        value={config.type}
                        onChange={(e) => handleTypeChange(e.target.value as ChartType)}
                        className="w-full rounded border border-outline-variant/30 bg-surface px-2.5 py-1.5 text-on-surface outline-none"
                      >
                        {(Object.entries(CHART_TYPE_LABELS) as [ChartType, string][]).map(([k, v]) => (
                          <option key={k} value={k}>{v}</option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label className="mb-1 block font-medium text-on-surface-variant/70">X 轴 / 类目字段</label>
                      <select
                        value={config.xAxis}
                        onChange={(e) => handleUpdateConfig((prev) => ({ ...prev, xAxis: e.target.value }))}
                        className="w-full rounded border border-outline-variant/30 bg-surface px-2.5 py-1.5 text-on-surface outline-none"
                      >
                        {availableKeys.map((k) => <option key={k} value={k}>{k}</option>)}
                      </select>
                    </div>
                  </div>

                  <div>
                    <label className="mb-1 block font-medium text-on-surface-variant/70">图表标题</label>
                    <input
                      type="text"
                      value={config.title || ""}
                      placeholder="请输入图表标题"
                      onChange={(e) => handleUpdateConfig((prev) => ({ ...prev, title: e.target.value }))}
                      className="w-full rounded border border-outline-variant/30 bg-surface px-2.5 py-1.5 text-on-surface outline-none"
                    />
                  </div>

                  {/* 类型提示 */}
                  {hint && (
                    <div className="rounded-md bg-primary/5 border border-primary/20 px-3 py-2 text-[11px] text-on-surface-variant/70 leading-relaxed">
                      💡 {hint}
                    </div>
                  )}

                  {/* 加载预设按钮 */}
                  <button
                    type="button"
                    onClick={handleLoadPreset}
                    className="w-full rounded border border-outline-variant/30 py-1.5 text-[11px] text-on-surface-variant/70 hover:bg-surface-container hover:text-on-surface transition-colors"
                  >
                    📋 加载「{CHART_TYPE_LABELS[config.type]}」示例数据
                  </button>

                  {/* 开关选项 */}
                  <div className="flex flex-wrap items-center gap-4 text-on-surface-variant/80 pt-1">
                    <label className="flex items-center gap-1.5 cursor-pointer select-none">
                      <input type="checkbox" checked={config.options?.showGrid !== false}
                        onChange={(e) => handleUpdateConfig((prev) => ({ ...prev, options: { ...prev.options, showGrid: e.target.checked } }))} />
                      显示网格
                    </label>
                    <label className="flex items-center gap-1.5 cursor-pointer select-none">
                      <input type="checkbox" checked={config.options?.showLegend !== false}
                        onChange={(e) => handleUpdateConfig((prev) => ({ ...prev, options: { ...prev.options, showLegend: e.target.checked } }))} />
                      显示图例
                    </label>
                    {(config.type === "line" || config.type === "bar" || config.type === "area" || config.type === "composed") && (
                      <label className="flex items-center gap-1.5 cursor-pointer select-none">
                        <input type="checkbox" checked={Boolean(config.options?.stacked)}
                          onChange={(e) => handleUpdateConfig((prev) => ({ ...prev, options: { ...prev.options, stacked: e.target.checked } }))} />
                        堆叠模式
                      </label>
                    )}
                    {config.type === "pie" && (
                      <label className="flex items-center gap-1.5 cursor-pointer select-none">
                        <input type="checkbox" checked={(config.options?.innerRadius ?? 0) > 0}
                          onChange={(e) => handleUpdateConfig((prev) => ({ ...prev, options: { ...prev.options, innerRadius: e.target.checked ? 30 : 0 } }))} />
                        空心环形
                      </label>
                    )}
                  </div>
                </div>

                {/* 2. 数据列与系列 */}
                <div className="space-y-3 border-t border-outline-variant/15 pt-4">
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-on-surface">2. 数据列与指标系列 ({config.series.length})</span>
                    <div className="flex gap-2">
                      <button type="button" onClick={() => setShowAddColumn(true)} className="rounded border border-primary/40 px-2 py-0.5 text-[11px] text-primary hover:bg-primary/5">+ 新增数据列</button>
                      <button type="button" onClick={handleAddSeries} className="rounded border border-outline-variant/30 px-2 py-0.5 text-[11px] text-on-surface-variant hover:bg-surface-container" title="从已有列中引用">+ 引用已有列</button>
                    </div>
                  </div>
                  <p className="text-[11px] text-on-surface-variant/50 leading-relaxed">
                    <strong>新增数据列</strong>：新字段 + 自动加入图表系列。&nbsp;
                    <strong>引用已有列</strong>：将数据表已有字段引用为新系列。
                  </p>
                  <div className="space-y-2">
                    {config.series.length === 0 ? (
                      <div className="rounded-md border border-dashed border-outline-variant/30 py-4 text-center text-[11px] text-on-surface-variant/40">
                        暂无系列，点击「新增数据列」开始
                      </div>
                    ) : (
                      config.series.map((s: ChartSeries, idx: number) => (
                        <div key={idx} className="flex items-center gap-2 rounded bg-surface-container-low p-2">
                          <span className="text-[11px] text-on-surface-variant/50 w-4">#{idx + 1}</span>
                          {/* Key 选择 */}
                          <SeriesKeySelect value={s.key} availableKeys={availableKeys} xAxis={config.xAxis}
                            onChange={(newKey) => handleUpdateConfig((prev) => {
                              const ns = [...prev.series]; ns[idx] = { ...ns[idx], key: newKey }; return { ...prev, series: ns };
                            })} />
                          {/* 显示名 */}
                          <input type="text" value={s.name} placeholder="显示名称"
                            onChange={(e) => {
                              const n = e.target.value;
                              handleUpdateConfig((prev) => { const ns = [...prev.series]; ns[idx] = { ...ns[idx], name: n }; return { ...prev, series: ns }; });
                            }}
                            className="flex-1 rounded border border-outline-variant/30 bg-surface px-2 py-1 text-xs text-on-surface" />
                          {/* 颜色 */}
                          <input type="color" value={s.color || DEFAULT_PRESET_COLORS[idx % DEFAULT_PRESET_COLORS.length]}
                            onChange={(e) => {
                              const c = e.target.value;
                              handleUpdateConfig((prev) => { const ns = [...prev.series]; ns[idx] = { ...ns[idx], color: c }; return { ...prev, series: ns }; });
                            }}
                            className="h-7 w-8 cursor-pointer rounded border border-outline-variant/30 bg-transparent p-0" />
                          {/* 组合图子类型 */}
                          {config.type === "composed" && (
                            <select
                              value={s.seriesType || "bar"}
                              onChange={(e) => {
                                const st = e.target.value as "line" | "bar" | "area";
                                handleUpdateConfig((prev) => { const ns = [...prev.series]; ns[idx] = { ...ns[idx], seriesType: st }; return { ...prev, series: ns }; });
                              }}
                              className="rounded border border-outline-variant/30 bg-surface px-1.5 py-1 text-[11px] text-on-surface"
                            >
                              <option value="bar">Bar</option>
                              <option value="line">Line</option>
                              <option value="area">Area</option>
                            </select>
                          )}
                          {/* 移除系列（保留列） */}
                          <button type="button" onClick={() => handleRemoveSeries(idx)} title="仅从系列中移除" className="p-0.5 text-on-surface-variant/40 hover:text-on-surface-variant">
                            <svg className="h-3.5 w-3.5" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><path d="M4 4l8 8M12 4l-8 8" /></svg>
                          </button>
                          {/* 删除列（含数据） */}
                          <button type="button" onClick={() => handleRemoveColumn(s.key)} title="彻底删除该数据列" className="p-0.5 text-error/60 hover:text-error">
                            <svg className="h-3.5 w-3.5" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"><path d="M5.5 2h5M2 4h12M4.5 4l1 9h5l1-9" /></svg>
                          </button>
                        </div>
                      ))
                    )}
                  </div>
                </div>

                {/* 3. 数据网格 */}
                <div className="space-y-3 border-t border-outline-variant/15 pt-4">
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-on-surface">3. 明细数据行 ({config.data.length} 行)</span>
                    <button type="button" onClick={handleAddDataRow} className="rounded border border-primary/40 px-2 py-0.5 text-[11px] text-primary hover:bg-primary/5">+ 添加数据行</button>
                  </div>
                  <div className="max-h-80 overflow-auto rounded border border-outline-variant/20 bg-surface">
                    <table className="w-full border-collapse text-left text-xs">
                      <thead className="sticky top-0 bg-surface-container-low font-medium text-on-surface-variant">
                        <tr>
                          <th className="border-b border-r border-outline-variant/20 px-2 py-1.5 w-8 text-center">#</th>
                          <th className="border-b border-r border-outline-variant/20 px-2 py-1.5 bg-primary/5 text-primary whitespace-nowrap">{config.xAxis || "X 轴"}</th>
                          {config.series.map((s: ChartSeries) => (
                            <th key={s.key} className="border-b border-r border-outline-variant/20 px-2 py-1.5 whitespace-nowrap">
                              <span style={{ color: s.color }}>{s.name}</span>
                              <span className="ml-1 text-[10px] text-on-surface-variant/40">({s.key})</span>
                            </th>
                          ))}
                          <th className="border-b border-outline-variant/20 px-2 py-1.5 w-8 text-center">删</th>
                        </tr>
                      </thead>
                      <tbody>
                        {config.data.length === 0 ? (
                          <tr><td colSpan={config.series.length + 3} className="py-6 text-center text-on-surface-variant/40">暂无数据，点击「添加数据行」开始录入</td></tr>
                        ) : (
                          config.data.map((row: Record<string, any>, rIdx: number) => (
                            <tr key={rIdx} className="hover:bg-surface-container-low/50">
                              <td className="border-b border-r border-outline-variant/15 px-2 py-1 text-center text-on-surface-variant/50">{rIdx + 1}</td>
                              <td className="border-b border-r border-outline-variant/15 p-1">
                                <input type="text" value={row[config.xAxis] ?? ""} onChange={(e) => handleCellChange(rIdx, config.xAxis, e.target.value)} className="w-full rounded bg-transparent px-1.5 py-0.5 outline-none focus:bg-surface-container-low focus:ring-1 focus:ring-primary/40" />
                              </td>
                              {config.series.map((s: ChartSeries) => (
                                <td key={s.key} className="border-b border-r border-outline-variant/15 p-1">
                                  <input type="text" value={row[s.key] ?? ""} onChange={(e) => handleCellChange(rIdx, s.key, e.target.value)} className="w-full rounded bg-transparent px-1.5 py-0.5 outline-none focus:bg-surface-container-low focus:ring-1 focus:ring-primary/40" />
                                </td>
                              ))}
                              <td className="border-b border-outline-variant/15 p-1 text-center">
                                <button type="button" onClick={() => handleRemoveDataRow(rIdx)} className="text-error/70 hover:text-error">✕</button>
                              </td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>
              </div>

              {/* 右侧预览 */}
              <div className="flex-1 bg-surface p-8 flex flex-col items-center justify-center overflow-hidden">
                <div className="w-full max-w-4xl rounded-xl border border-outline-variant/20 bg-surface-container/10 p-6 shadow-sm">
                  {config.title && <div className="mb-4 text-center text-base font-semibold text-on-surface">{config.title}</div>}
                  <div className="h-[460px] w-full">
                    <ChartRenderer config={config} />
                  </div>
                </div>
              </div>
            </div>
          ) : (
            <div className="h-full w-full p-6 flex flex-col space-y-3 bg-[#191c1a]">
              <div className="text-xs text-on-surface-variant/70">直接编辑 JSON 配置：</div>
              <textarea value={jsonText} onChange={(e) => handleJsonChange(e.target.value)} spellCheck={false}
                className="flex-1 w-full resize-none rounded-lg border border-outline-variant/25 bg-[#222724] p-4 font-mono text-xs text-[#dfe7e3] outline-none focus:border-primary/50" />
              {jsonError && <div className="rounded-md border border-error/30 bg-error/10 px-4 py-2 text-xs text-error">JSON 格式语法错误: {jsonError}</div>}
            </div>
          )}
        </div>
      </div>

      {showAddColumn && (
        <AddColumnDialog onConfirm={handleConfirmAddColumn} onCancel={() => setShowAddColumn(false)} />
      )}
    </>,
    document.body,
  );
}

export const ChartBlock = createReactBlockSpec(
  {
    type: "chart",
    propSchema: { data: { default: JSON.stringify(DEFAULT_CHART_CONFIG) } },
    content: "none",
  },
  {
    render: (props: any) => {
      const { block, editor } = props;
      const editable = (editor as any).isEditable !== false;
      // eslint-disable-next-line react-hooks/rules-of-hooks
      const [isEditing, setIsEditing] = useState(false);
      // eslint-disable-next-line react-hooks/rules-of-hooks
      const config = useMemo(() => parseChartConfig(block.props.data), [block.props.data]);

      // eslint-disable-next-line react-hooks/rules-of-hooks
      useEffect(() => {
        if (!isEditing) return;
        const prev = document.body.style.overflow;
        document.body.style.overflow = "hidden";
        const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setIsEditing(false); };
        window.addEventListener("keydown", onKey);
        return () => { document.body.style.overflow = prev; window.removeEventListener("keydown", onKey); };
      }, [isEditing]);

      // eslint-disable-next-line react-hooks/rules-of-hooks
      const handleSave = useCallback(
        (newConfig: ChartConfig) => {
          editor.updateBlock(block, { props: { data: JSON.stringify(sanitizeChartConfig(newConfig), null, 2) } });
          setIsEditing(false);
        },
        [block, editor],
      );

      return (
        <div className="group relative my-3 w-full overflow-hidden rounded-lg border border-outline-variant/20 bg-surface-container/30 p-4 transition-shadow hover:shadow-sm">
          <div className="mb-3 flex items-center justify-between border-b border-outline-variant/15 pb-2">
            <div className="flex items-center gap-2">
              <span className="font-mono text-[11px] text-on-surface-variant/50">
                {CHART_TYPE_LABELS[config.type] || "CHART"}
              </span>
              {config.title && <span className="font-semibold text-xs text-on-surface">{config.title}</span>}
            </div>
            {editable && (
              <button type="button" onMouseDown={(e) => e.preventDefault()} onClick={() => setIsEditing(true)}
                className="rounded-md border border-outline-variant/40 px-2.5 py-1 text-xs text-on-surface-variant hover:bg-surface-container hover:text-on-surface transition-colors flex items-center gap-1.5">
                <span>✏️</span><span>全屏编辑图表</span>
              </button>
            )}
          </div>
          <ChartRenderer config={config} />
          {isEditing && <ChartFullscreenModal initialConfig={config} onSave={handleSave} onCancel={() => setIsEditing(false)} />}
        </div>
      );
    },
  },
)();
