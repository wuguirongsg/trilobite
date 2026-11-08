# 工作区 HTML 应用内嵌预览（REQ-209）验证证据

- 日期：2026-11-08
- 版本：0.4.58 → 0.4.59
- 提交：08a77e6e

## 用户要求（原样要点）

1. fileKind 判定新增 `isHtmlFile`（.html/.htm，扩展名大小写不敏感）；
2. FileWorkspace 参照 Markdown 预览实现「源码/预览」切换，默认进预览；
3. 预览 iframe 指向 `convertFileSrc` 解析后的工作区绝对路径，不新增任意路径读取通道；
4. 未保存草稿用 `srcdoc` 渲染当前文本，保存后切回 `src` 加载真实文件；
5. 补必要单测，跑通测试与类型检查，不破坏现有 Markdown/图片预览。

## 改动文件清单

| 文件 | 类型 | 说明 |
|------|------|------|
| `ui/src/lib/fileKind.ts` | 修改 | 新增 `HTML_EXT` 与 `isHtmlFile`；HTML 仍在 `TEXT_EXT` 内，`classifyWorkspaceFile` 仍返回 `text` |
| `ui/src/lib/htmlPreview.ts` | 新增 | `assetDirectoryUrl`（asset URL → 目录 URL）、`buildDraftDocument`（草稿注入 `<base>`，属性转义） |
| `ui/src/components/workspace/HtmlPreview.tsx` | 新增 | 预览组件：已保存走 `src`、草稿走 `srcDoc`，沙箱、加载与失败态 |
| `ui/src/components/workspace/FileWorkspace.tsx` | 修改 | Markdown 的切换条泛化为「可渲染文件」，HTML 默认预览；保存失败入口按 `isRenderable` 改判 |
| `ui/src/i18n/locales/zh-CN.json`、`en-US.json` | 修改 | 新增 `html_edit` / `html_preview` / `html_preview_loading` / `html_preview_failed` |
| `ui/src/lib/fileKind.test.ts` | 修改 | 新增 `isHtmlFile` 用例（含大写、`.htm`、非 HTML、仍属 text） |
| `ui/src/lib/htmlPreview.test.ts` | 新增 | 6 例：目录 URL（含 Windows 编码路径）、head 内注入、无 head 前置、无目录原样返回、属性转义 |
| `ui/src/components/workspace/HtmlPreview.test.tsx` | 新增 | 3 例：已保存走 asset src、草稿 srcdoc + base、解析失败提示 |
| `ui/src/components/workspace/FileWorkspace.test.tsx` | 新增 | 3 例：HTML 默认预览并可切源码、Markdown 行为不回归、普通代码文件无切换条 |
| 版本派生文件 | 修改 | `version.json`、两份 `package.json`、`tauri.conf.json`、`Cargo.toml`、`pyproject.toml`、`ui/src/generated/version.ts` |

## 安全口径（实现说明）

- iframe 的 `src` 只来自 `api.resolveWorkspacePath(relativePath, projectId)` + `convertFileSrc`，
  即与图片/Markdown 图片同一套既有通道；没有新增任意路径读取能力，目标始终落在当前工作区。
- `sandbox="allow-scripts allow-forms allow-modals"`：**不含** `allow-same-origin`、
  `allow-top-navigation`。文档处于不透明源，读不到父窗口 DOM，也拿不到宿主 `__TAURI_INTERNALS__`。
- 未改 CSP（`tauri.conf.json` 仍是 `csp: null`），未放宽 assetProtocol 范围（仍 `["**"]`，但入口只喂工作区路径）。

## 验证结果（可核对）

| 项目 | 命令 | 结果 |
|------|------|------|
| 定向单测 | `npx vitest run src/lib/fileKind.test.ts src/lib/htmlPreview.test.ts src/components/workspace/HtmlPreview.test.tsx src/components/workspace/FileWorkspace.test.tsx` | 4 文件 / 18 用例 passed |
| 类型检查 | `npx tsc --noEmit` | exit 0，无错误 |
| 全量单测 | `npx vitest run` | 113 文件，**1022 passed / 1 failed** |
| 生产构建 | `cd ui && npm run build` | `✓ built in 53.57s`，file-viewer 资源 9/9 复制完成 |
| 版本一致性 | `pnpm version:check` | `0.4.59 一致（真源 version.json）` |

唯一的失败项为 `src/components/sidebar/ProjectSwitcher.test.tsx` 的
`localStorage.getItem` 报 `Cannot read properties of undefined`，是 Node 22 + jsdom 环境下的既有问题
（本仓库 2026-11-06 起多次记录同一基线失败），本次未触碰该文件与相关实现。

## 未验证范围（不作为已完成主张）

- **真实 Tauri 运行时下的 asset 协议在 iframe 中的渲染**：自动化环境无法起原生 webview，
  `asset://` 自定义协议只在 Tauri 里存在，因此「iframe 能否真的显示页面」只能由用户在新包里打开 HTML 确认。
  jsdom 用例验证的是属性与路径来源，不等于原生渲染成功。
- 若原生侧出现 asset 在沙箱 iframe 被拦截的情况，可行的兜底是把草稿路径（`srcDoc` + `base`）改为
  唯一的渲染方式（读文件文本后 srcdoc 渲染），已具备现成实现基础，不需要新通道。
- 未在 `features.json` 新增条目（本轮为界面增量，沿用近期同类交付「features 不变」的口径）。
