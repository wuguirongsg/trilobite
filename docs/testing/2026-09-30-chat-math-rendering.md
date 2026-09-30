# 对话回复 LaTeX 数学公式渲染（2026-09-30）

需求：REQ-54（项目需求池）。用户要求「智能体对话回复的内容里面能渲染 LaTeX 数学公式」，覆盖行内与块级两类。

## 结论

对话消息的 Markdown 管线（`highlightChatCode.ts` 的 `chatMarked`）已支持：

- 行内 `$...$` → KaTeX inline 渲染；
- 块级 `$$...$$`（独立成块与紧跟段落两种写法）→ KaTeX display 渲染；
- 代码围栏 / 行内代码中的 `$` 保持原文；
- `\$` 转义、含空白的货币式 `$100 …` 不误渲染；
- 非法 LaTeX 抛错被捕获，回退显示原始源码，不白屏；
- 暗色主题下公式继承文字颜色，可读。

## 改动文件

| 文件 | 说明 |
| --- | --- |
| `ui/src/components/agent/chatMath.ts`（新增） | marked 行内/块级扩展 + `katex.renderToString` 渲染与回退（`throwOnError`、`trust:false`、单条 4000 字符上限） |
| `ui/src/components/agent/chatMath.test.ts`（新增） | 15 项单测：匹配规则、渲染输出、代码围栏/转义/货币式排除、非法公式回退、与列表/加粗共存 |
| `ui/src/components/agent/highlightChatCode.ts` | 在 `chatMarked` 注册两个扩展 |
| `ui/src/components/agent/MarkdownContent.tsx` | 引入 `katex/dist/katex.min.css`（Vite 按相对 base 产出，兼容自定义协议 nonce） |
| `ui/src/App.css` | display 公式横向滚动、错误回退配色（浅/深） |
| `ui/package.json` + `pnpm-lock.yaml` | `katex: 0.16.47` 声明为 ui 直接依赖（版本已存在于本机 pnpm store，来自 mermaid 传递依赖） |

## 验证证据（本机，2026-09-30）

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| 相关单测 | `cd ui && node node_modules/vitest/vitest.mjs run src/components/agent/chatMath.test.ts src/components/agent/highlightChatCode.test.ts src/components/agent/MessageBubble.test.tsx` | 3 files / 58 tests passed |
| 全量前端测试 | `cd ui && node node_modules/vitest/vitest.mjs run` | 41 files / 269 tests passed |
| 类型检查 | `cd ui && node node_modules/typescript/bin/tsc --noEmit` | exit 0 |
| 生产构建 | `cd ui && node node_modules/vite/bin/vite.js build` | ✓ built in 37.9s；`ui/dist/assets` 含 `KaTeX_*.woff2/woff/ttf` |
| lockfile 同步 | `pnpm install --frozen-lockfile --lockfile-only --offline` | `Done in 398ms`（无 OUTDATED_LOCKFILE） |
| 真实浏览器渲染 | Playwright/Chromium 加载 `file:///tmp/math_preview.html`（由 `parseChatMarkdown` 输出 + KaTeX CSS 组装） | `.katex`=12，`.katex-display`=4，`.chat-math-error`=0；未闭合 `$x^2`、`\$100`、`$100 到 200 元`、代码块 `$a^2$` 均保持原文 |
| 视觉确认 | 浅色/深色双栏截图 | 见 `docs/testing/assets/2026-09-30-chat-math-render.png`（分式/上下标/求和号真实排版，深色栏颜色正常） |

首个失败点与修复：扩展 `name` 为 `chatMathInline` 而 token `type` 写成 `chatMath`，marked 按 `token.type` 查 renderer，导致 `Token with "chatMath" type was not found`；改为类型与 name 一致后 15 项单测全绿。

## 未验证 / 限制

1. **未在真实 Tauri 应用窗口确认**：当前运行中的 Vite 是 `--mode no-watch`（关闭 HMR 与文件监听），改动不会自动热更新；需重载窗口或重启开发栈后才能看到效果，截图证据来自 headless Chromium 而非应用窗口。
2. **受管 UI 构建依赖层需重生成**：`feat-runtime-ui-build-catalog` 的构建依赖层是预生成、锁定并裁剪的产物；新增 ui 直接依赖 `katex` 后，走受管工具链构建时需要重新生成该层，否则可能出现找不到 `ui/node_modules/katex`。本机源码模式（`ui/node_modules` 已建立 katex 链接）不受影响。本次未运行受管构建路径。
3. **流式未闭合行为**：`$$` 尚未闭合时按原文显示，闭合后才渲染（未做 pending 态，与 mermaid 围栏的 pending 处理不同）。
4. **范围**：只覆盖对话消息渲染（`MarkdownContent`）；工作区 Markdown 预览（`MarkdownPreview`，react-markdown）未纳入本次范围。
5. 本次没有重编 Rust、没有改 sidecar，也没有触碰凭据/代际指针等监督边界。

## 第二轮（2026-09-30 12:06）：真实窗口暴露的「块级公式吞掉正文」缺陷与修复

**现象（用户真实窗口截图）**：同一条消息里，前半段（标题、加粗、行内代码、行内公式）显示为**原始 Markdown 源码**，后半段（从 `$$\cos(\alpha+\beta)=...$$` 起）正常排版，看起来像"渲染到一半断了"。

**定位（可复现）**：

1. 读会话存储 `~/.trilobite-dev/conversations/dfa219c4-….json`：确认该内容是**一条 1409 字符的助手消息**（不是两条），且不含 ```mermaid 围栏，所以 `splitChatMarkdown` 只产出 1 段。
2. 用该消息原文跑 `parseChatMarkdown` 复现：输出里恰好 1 个 `chat-math-error` 回退段，**回退段从 `` `$…$` `` 之后的 `$$…$$` 开始，到 `$$\sin^2\theta+\cos^2\theta=1$$` 结束**——与截图边界完全一致。
3. 根因两条：
   - `chatMathBlockExtension.start` 用 `indexOf("$$")` 给段落断句 → 行内代码里的 `$$…$$` 示例把段落从中间切断（留下孤立反引号），并让词法器落到一个以 `$$` 开头的片段上；
   - 块级正则 `^\$\$([\s\S]+?)\$\$` 允许内容跨任意行 → 该片段一路吞到下一个真正的 `$$`（约 300 字，含标题与行内公式），交给 KaTeX 解析失败后走 `mathFallback`，整段以**转义原文**呈现。

**修复**：

- 块级公式改为两种「行锚定」形态：围栏式（`$$` 独占一行 + 闭合 `$$` 必须落行尾）与单行式（整行 `$$...$$`，内容不含 `$`/换行）；内容不再能跨段吞噬。
- `start` 只在**行首 `$$`**（`\n$$`）处断句，行内 `$` 一律交给行内扩展。
- `isMathBody` 增加反引号护栏：候选体含反引号则放弃渲染，避免把行内代码切开。

**修复后验证**：

- 同一真实消息复跑：`chat-math-error` = **0**（修复前 1）；`<h2>`、`<strong>行内代码</strong>`、`<code>$…$</code>、<code>$$…$$</code>` 全部正常，`chat-math` 15 处 / `katex` 33 处全部渲染。
- 新增 4 项回归测试：孤立 `$$` 不吞后续正文、两个块级公式各自成块、未闭合 `$$` 保持原文、段内 display 公式。
- 全量前端 **41 files / 273 tests 通过**；`tsc --noEmit` exit 0；`vite build` 成功（34.55s）。
- 仍未在真实应用窗口复核本轮修复：运行中的 Vite 为 `--mode no-watch`，需重载窗口或重启开发栈。
