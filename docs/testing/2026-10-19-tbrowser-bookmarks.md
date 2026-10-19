# Tbrowser 收藏夹（2026-10-19，experimental，REQ-118）

## 目标

1. 地址栏右侧 ⭐：点击把当前网页加入/移出收藏。
2. 地址栏右侧收藏夹图标：下拉面板，点条目在**新标签**打开。
3. 设置页「收藏夹」区：逐条删除与清空。

## 交互通道（沿用既有约束）

工具栏与设置页都是 `data:` 固定文档，CSP `script-src 'none'`，页面自身不含脚本。
所有操作仍是 **表单 GET → `https://trilobite-chrome.invalid/...` / `https://tbrowser.invalid/...`
→ host 导航拦截 → 白名单解析**：

| 入口 | 路由 | 命令 |
|---|---|---|
| ⭐ | `/bookmark/toggle` | `ToolbarCommand::BookmarkToggle` |
| 收藏夹图标 | `/bookmark/panel` | `ToolbarCommand::BookmarkPanel` |
| 面板条目 | `/bookmark/open/<id>` | `ToolbarCommand::BookmarkOpen(u32)` |
| 面板底部「管理收藏夹」 | `/settings` | `ToolbarCommand::Settings` |
| 设置页删除 | `/bookmarks/remove?id=<id>` | `internal_pages::Command::BookmarkRemove` |
| 设置页清空 | `/bookmarks/clear` | `internal_pages::Command::BookmarkClear` |

收藏条目只按 **host 分配的 id** 寻址，页面永远不能让 host 去打开一个自己拼出来的 URL。
`bookmark_id` 只接受正十进制且 ≤10 字符。

## 下拉面板怎么「拉下来」

工具栏视图高度由 `host::ToolbarTick` 在 92 / 40 之间动画。面板打开时目标高度变为
`92 + PANEL_HEIGHT(340)`，整个 chrome 视图向下扩展，面板（`position:absolute; top:96px`）
成为真实可见内容而不是被 `overflow:hidden` 裁掉。同时 `menu = controls_open() || panel`
让地址栏保持展开，面板关闭后因粘滞保持展开，滚动页面才收起。
页面滚动（`native_scroll_down`）与导航提交（`on_load_end`）都会关掉面板。

## 数据

`<profile>/tbrowser-bookmarks.json`：

```json
{"version":1,"items":[{"id":3,"title":"示例","url":"https://example.com/","addedAt":1792...}]}
```

- 上限 200 条，`MAX_BYTES` 256 KB；
- 原子替换（`<name>.<pid>.tmp` → rename）、权限 `0600`、`O_NOFOLLOW`、拒绝符号链接；
- 只接受 `http://` / `https://`，长度 ≤8192，标题按字符截断到 300；
- **加载时重新校验**每个条目：手工改文件写入 `javascript:` 之类会被丢弃；
- 上限/写入失败/非网页页面都会在标签条给出可见提示，不静默失败。

## 验证

- `cd experiments/cef-browser && cargo test --locked --no-default-features`：**63 passed**
  - `bookmarks::tests`：toggle 顺序与幂等、拒绝本地页/超长/危险 scheme、上限 200、
    payload 可被 `JSON.parse`、磁盘往返与恶意文件清洗
  - `bookmark_intents_stay_bound_to_ids_and_the_fixed_documents`：id 边界、只允许固定工具栏文档、
    拒绝 redirect / 无 gesture / 带 query 的变体
  - `bookmark_management_is_settings_only_and_ids_are_bounded`：删除/清空只接受设置页来源
  - `sync_script_carries_bookmarks_as_parsed_data`、同步脚本仍过 `node --check`
- `./scripts/tbrowser-build.sh`：重新编译、打包、`codesign --verify --deep --strict` 通过
- 二进制内可查到 `tbrowser-bookmarks.json`、`bookmark/panel`、`bookmarks/remove`、`收藏夹`、`管理收藏夹`

## 未验证

- 真实窗口内星标/面板/设置页的手工观感：面板高度 340 是否合适、条目过多时的滚动、
  以及地址栏和面板同时展开时的视觉过渡，需要用户在有头窗口实测。
- 收藏文件与关闭浏览器并发写入的极端情况未做压力测试（同 SessionStore 的策略）。
