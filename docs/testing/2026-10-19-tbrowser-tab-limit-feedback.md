# Tbrowser 标签上限：可见反馈（2026-10-19，experimental，REQ-117）

## 现象

标签数达到上限（`MAX_TABS = 12`，`experiments/cef-browser/src/lib.rs`）后：

- 点工具栏「+」：无任何反应。
- 点页面中 `target=_blank` / `window.open` 链接：无任何反应。

`host::open_tab` 实际返回了 `Err("标签已达上限（12 个），请先关闭一个。")`，但
`ToolbarCommand::TabNew`、`OpenTabTask`、`open_settings` 三个调用点都只
`eprintln!`，界面上没有任何提示，用户会误以为浏览器卡死。

## 改动

1. `assets/toolbar-sync.js`：`syncToolbar` 增加第 5 个参数 `tabsFull`；达到上限时给
   「+」按钮加 `.full` 类并把 title 改为「标签已达上限，请先关闭一个」。标签条在
   地址栏收起时仍保留 40px，按钮状态因此在任何状态下都可见。
2. `assets/toolbar-notice.js`（新）：`toolbarNotice(encoded)` 在 `.tabsbar` 内创建
   `role="status"` 的提示元素，写入 `textContent`，4 秒后自动隐藏。文本由 host 提供、
   以 base64 传参，不参与任何字符串拼接。
3. `assets/toolbar.html`：新增 `.newtab.full` 与 `.notice` 样式（红色提示条，不参与
   `-webkit-app-region: drag`）。
4. `src/lib.rs`：`toolbar_sync_script` 增加 `tabs_full` 参数；新增
   `toolbar_notice_script(text)`。
5. `src/host.rs`：`sync_toolbar` 按 `tabs.len() >= MAX_TABS` 传给工具栏；新增
   `announce_tab_limit()` 与 `report_tab_open_failure(origin, message)`，在
   `ToolbarCommand::TabNew`（origin=`toolbar`）与 `OpenTabTask`（origin=`popup`）
   失败且确实达到上限时触发提示。非上限失败（上一个标签尚在创建、窗口未就绪）保持
   只写日志，避免误导。

上限值本身未改动。

## 验证

- `cd experiments/cef-browser && cargo test --locked --no-default-features`：56 passed
  - `tab_limit_notice_is_visible_data_not_code`（含恶意引号的文案仍是数据、脚本通过 `node --check`）
  - `generated_toolbar_script_is_valid_javascript`（带 `tabs_full=true`）
  - `toolbar_has_no_page_scripts_or_remote_assets_and_sync_escapes_urls`（断言新参数拼进脚本尾部）
- `./scripts/tbrowser-build.sh`：重编译、打包、签名校验通过，稳定副本已刷新
- 产物二进制内可查到 `标签已达上限`、`请先关闭一个`、`toolbar_notice_script`、
  `notice.timer`、`classList.toggle('full'`

## 未验证

- 真实窗口内点「+」与点 `target=_blank` 链接的手动观感（需用户在有头窗口实测）。
- 12 个标签时的内存占用与响应速度未重新测量，上限值沿用既有边界。
