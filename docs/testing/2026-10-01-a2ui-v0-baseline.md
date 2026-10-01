# A2UI V0 真实新闻样本基线（2026-10-01）

## 样本与边界

- 用户提供的 15:32 左右桌面截图：完整窗口 2560×1790，附件 SHA-256 前缀 `3f4d7e6a8859`。截图中聊天区宽，但生成 surface 缩成窄列。
- 同次开发数据根的对话快照：SHA-256 前缀 `28f928cc5baa`。只读提取组件形状与字段覆盖率，未将私人对话或原文 URL 复制进仓库。
- 截图发生在最新 dev 进程启动之前；当前 Vite/Tauri 于 15:37:43～15:37:46 启动，sidecar 于 15:38:07 启动。`dev:no-watch` 不会把后续源码修改自动装入运行中的进程，因此该截图不能证明 15:37 宽度修复的实机结果。

## 已确认的实际生成结构

| 指标 | 结果 |
|---|---:|
| `render_ui` surface | 1 个，`themeId=editorial` |
| 组件 | 17 个：NewsItem 8、Section 3、List 3、Text 2、Column 1 |
| 新闻字段 | 8 条均有 headline、summary、source、url、time；原文链接的可达性和时间真实性未核实 |
| 图片地址 | 3/8 条有 imageUrl；截图可见头条图，其他图片实际加载情况未核实 |
| 主次与栏目 | 1 条 lead、3 个 editorial 栏目 |
| 重复标题 | surface 的可见 title 之外，根组件首项又输出一条同义 headline Text |
| 工具轨迹 | `get_current_time`、`consult_world`、`render_ui`；该轮未调用 `fetch_article_previews`，不能据此断定每张图片或时间已从原文核实 |

## 本轮修复与验证

- 此样本暴露的重复标题已在渲染器按「同义首项 headline」去重；不同的正文标题仍保留。前端组件回归及 TypeScript 检查通过。
- 上轮的 surface `w-full` 修复、新闻自动补图和至少一张可核实图片门槛已有机器测试；这些改动尚缺新进程中的窗口截图和真实链接/图片点击验证。

## 下一次 V0 实测

完全重启最新 UI/sidecar 后，在新会话重新发送固定新闻输入；记录代码提交、窗口宽度、缩放、主题、`render_ui` JSON 和完整窗口截图。先检查宽度与标题是否已修复，再核对每条原文链接、时间与图片实际加载。旧 surface 快照不算新生成结果；新闻/对比/表单各 3 次的稳定性验收仍未完成，相关 `passes` 保持 false。
