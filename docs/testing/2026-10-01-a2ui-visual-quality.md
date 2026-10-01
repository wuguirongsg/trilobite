# A2UI 视觉质量回归记录（2026-10-01）

## 真实失败样本

用户第一次截图显示长摘要抢占首屏与等权重卡片。V1/V2 首轮改造后，用户在真实开发窗口复测「看下今天有哪些新闻」：可见标题与头条已有层级，但下面仍是长标题清单，缺少逐条摘要、来源、时间、链接、配图及清晰栏目边界。

只读检查该次会话的 surface 快照：`title=今日要闻 · 10月1日`，组件为 1 条头条卡、3 个 Section、16 个纯 Text 新闻行；Section 的 `subtitle` 被当成该组共享来源。模型一次展示 17 条，超过首页 8 条的目标。这是模型实际输出结构的问题，不能仅靠把字号调大解决。

## 已实施的改造

- `render_ui` 的可见 `title` 与上下文 `summary` 已分离；旧快照仍可回放，surface 字号和阅读宽度已调整；嵌入的 Markdown 继承 Text 排版角色。
- 新闻新增 `NewsItem`：`headline`、`summary`、`source`、公开 HTTP(S) `url` 必填；`time`、原文 `imageUrl`、图片说明与 `category` 可选；`lead` / `standard` 两种密度。UI 明确给出“阅读原文”，原文链接通过应用现有外链路由打开系统浏览器。
- `Section.variant=editorial` 给栏目加独立边界；新闻配图和发布时间由 `fetch_article_previews` 从原文页公开元信息批量读取，缺失时不编造。窄面板按容器宽度折列，图片加载失败则撤掉图片区。
- 生成技能、Agent 能力指引与 `render_ui` 描述同步：新闻首页最多 8 条，逐条来源/链接/摘要，至少尝试查头条配图，不能把一组来源放在 Section subtitle，也不能输出纯标题 Text 列表。

## 机器验证

| 检查 | 结果 |
|---|---|
| `sidecar`: `PYTHONPATH=. pytest -q tests/test_a2ui_contract.py tests/test_article_preview.py` | 42 passed；覆盖必填字段、URL 拒绝、本地地址拒绝、原文元信息解析与工具注册 |
| `sidecar`: `PYTHONPATH=. pytest -q tests/test_tools_catalog.py tests/test_research_agent_dsml.py` | 28 passed；工具目录与 Agent 工具路由未回归 |
| `ui`: `pnpm exec vitest run src/components/a2ui` | 5 files / 52 tests passed；覆盖 NewsItem 文字、来源、时间、原文链接、配图与栏目形制 |
| `ui`: `pnpm exec tsc --noEmit` | 通过 |
| `ui`: `pnpm build` | 通过；20 套主题色板对比度门禁通过，最紧 4.53:1 |
| `git diff --check` | 通过 |

## 尚未通过的验收

新增新闻组件交付后，还没有再次用真实模型在开发窗口生成新闻页，也没有完成宽窄窗口的人眼截图对照与原文链接/远程配图点击验证。自动化测试证明目录、校验器和渲染器接通，不能证明模型会稳定使用它们。`feat-a2ui-composition-quality`、`feat-a2ui-surface-hierarchy`、`feat-a2ui-news-rich-items` 因此保持 `passes=false`。

复测固定流程：重启加载最新源码且启用 `TLB_A2UI_ENABLED=1` 的开发应用；同一新闻输入生成至少 3 次，记录 `render_ui` JSON 和截图；检查每条均有标题、1～2 句正文摘要、来源、可打开的原文链接，时间/图片与原文元信息一致；头条有可核实配图时应展示，没获取到时不得虚构；首页最多 8 条，栏目边界清楚，窄窗不裁切。对比与表单场景仍按设计计划继续复测。
