# A2UI · R0 固定基线（2026-10-05）

状态：**implemented（只读留档）**。本文件是 [Radix 综合改造方案](../design/2026-10-05-a2ui-radix-integrated-renovation-plan.md)
§6 R0 的交付物（需求 REQ-67 / 任务 R0-1）：为后续 R2/R3/R4/R5 切片固定同一份输入、
截图与体积数字，作为回归与体积对照的基准。

边界：**未改动生产渲染器、A2UI catalog 与 `features.json`**。新增文件全部在 `ui/dev/`、
`ui/scripts/` 与 `docs/testing/`，不进入 `vite build` 的 `rollupOptions.input`。

## 1. 四类固定样本

落盘于 `ui/dev/a2ui-baseline-fixtures.ts`，同一份输入可复现：

| 键 | themeId | 构成 |
|---|---|---|
| `news` | editorial | 1 条头条 `NewsItem(lead)` + 2 个 `Section(editorial)` 共 7 条次要报道（8 条总量，含 2 张配图） |
| `task` | technical | 复用隔离试验样本：8 行 `DataTable` + 6 项单选 + 3 项多选（与既有截图同源） |
| `entity` | premium | 3 条 `EntityItem`（缩略图 + 属性行 + 出处 + 外链） |
| `comparison` | serious | 3 个 `Stat` + 5 列 `DataTable` + 一组 `ChoiceGroup` 单选 |

配图说明：渲染器的 `safeWebUrl` 闸门拒绝本机 IP 与无点域名，本地文件无法穿过，
故样本统一使用公网占位图（`picsum.photos`，公开服务），只为固定版面，不主张是真实报道配图。

## 2. 截图

目录 `docs/testing/assets/2026-10-05-a2ui-radix-baseline/`，共 **20 张**（`manifest.json` 附字节数）：

- **现状**（现有 A2UI 渲染器）：`current-{样本}-{wide|narrow}-{light|dark}.png`，
  4 样本 × 2 宽度（920 / 420 CSS px）× 2 明暗 = 16 张。
- **候选**（隔离 Radix Themes 试验页）：`candidate-task-{wide|narrow}-{light|dark}.png`，4 张。
  试验页目前只有任务样本，故候选仅覆盖 `task`。

复现：`python3 ui/scripts/capture-a2ui-baseline.py`（本机已装 Playwright + Chromium）。
脚本在截图前会把 `loading="lazy"` 的配图改为 eager 并等待全部加载，避免截到缺图版面。

## 3. 体积与耗时基线

见同目录 `metrics.json`。要点（`npm run build`，HEAD `d088cbc`）：

| 指标 | 数值 |
|---|---:|
| dist CSS 合计 | 311,128 B（3 文件） |
| 其中 A2UI 相关 CSS（`App-*.css`） | 86,647 B（gzip 16,245 B） |
| dist JS 合计 | 27,730,402 B（160 文件；以 mermaid/cytoscape/monaco 为主） |
| A2UI 渲染器所在共享 chunk（`SettingsVoiceTab-*.js`） | 959,715 B（gzip 287,989 B），与设置/语音模块同块，**无法单独归因 A2UI** |
| 字体回退 | 仓库 **无 `@font-face`**，系统字体栈，0 webfont 字节 |
| surface 挂载耗时（dev 代理） | news 66.3 / task 39.9 / entity 27.3 / comparison 30.1 ms |

对照：隔离试验用的 `@radix-ui/themes@3.3.0` `styles.css` 单文件 **812,667 B**
（`tokens.css` 177,439 + `components.css` 431,889），远大于当前 A2UI 自有 CSS 的 86,647 B。

**限制（未验证范围）**：上述挂载耗时为 dev 模式代理值（模块已加载后），**不是生产首屏**；
生产首屏耗时需要完整应用 + sidecar，本轮未测。A2UI JS 字节无法从共享 chunk 中单独分离，
R5 若需精确增量，须先做 chunk 归因。

## 4. 基线暴露的构图问题（供 R4 参考）

现状截图印证了改造方案的核心判断——问题在**构图**而非组件细节：

- `news`：头条与次要条目标题字号接近，整体呈**等权堆叠**，缺少视觉重心。
- `entity`：宽屏为 2 列网格、第 3 条换行靠左，页面下半留白大；窄屏改单列。
- `comparison`：`Stat` + `DataTable` + `ChoiceGroup` 自上而下分区清楚，是三例中层级最明确的一个。

## 5. 下一步

按 [改造方案](../design/2026-10-05-a2ui-radix-integrated-renovation-plan.md) 与本轮排序：
先用本基线走 **R2（图标 adapter）** 与 **R4（场景模板）**；R3 每片须与本目录现状截图逐项对照；
R1（Themes 生产接入）保持条件触发，未通过"不污染 app shell + 体积"门槛不启动。
