# Tbrowser 收藏夹平铺网格 + 站点图标（REQ-119）

日期：2026-10-19
范围：`experiments/cef-browser`（工具栏文档、同步脚本、宿主 favicon 采集、前端单测）
状态：implemented（前端/宿主逻辑有程序化验证），真实窗口视觉验收未做

## 需求

用户在收藏夹面板截图上标注：希望收藏项像截图那样**等宽平铺**，而不是一行一条；
并希望**顶部标签栏与收藏夹**都显示网站图标，像其他浏览器一样。

## 实现

### 1. 收藏夹平铺网格

- `assets/toolbar.html`：`.panel-list` 由单列列表改为
  `display:grid; grid-template-columns:repeat(auto-fill,minmax(180px,1fr)); gap:10px`，
  列数随面板宽度自适应，行内等高。
- 每项 `.panel-tile`：图标槽 + 单行标题（省略号）+ 域名，整块是一个提交按钮，
  仍然走固定 `bookmark/open/<id>` 表单，不引入脚本桥。
- 空态、底部「管理收藏夹」保持原样。

### 2. 站点图标来源链

| 顺序 | 来源 | 说明 |
|---|---|---|
| 1 | CEF `on_favicon_urlchange` | Chromium 已解析页面声明的 icon（含 `<link rel=icon>` 与 origin favicon） |
| 2 | `origin + /favicon.ico` | 收藏项没有 CEF 解析结果，或页面未声明 |
| 3 | 首字母色块 | 图片加载失败、非 http(s) 页面（如新标签页显示 `T`） |

- `src/lib.rs`：新增 `MAX_ICON_URL`(2048) 与 `icon_url()` —— 只接受
  `http`/`https`（须带 `//`）与 `data:image/`，其余 scheme（`javascript:`、`file:`、
  `blob:`、空串、超长）一律丢弃；`TabView` 增加 `icon` 字段，`tabs_payload` 在输出前
  再过滤一次。
- `src/host.rs`：`TabEntry` 增加 `icon`；`DisplayHandler::on_favicon_urlchange` 取第一个
  通过白名单的 URL（`mark_icon`）；跨站点导航（`mark_url` 比对 host）时清空旧图标，
  避免新页面配旧站标。
- `assets/toolbar-sync.js`：`iconNode()` 同一套白名单校验（页面数据不得成为任意 src），
  `<img referrerpolicy="no-referrer">` 不向站点回传工具栏来源，`error` 事件就地替换为首字母
  badge，标签栏与收藏夹布局都不会因缺图标而塌陷。

### 3. CSP 放宽范围（唯一安全边界变化）

`toolbar.html` 的 CSP 从 `default-src 'none'` 放宽一条：

```
img-src https: http: data:
```

`script-src`/`connect-src` 仍为 `'none'`，`form-action` 仍只允许
`https://trilobite-chrome.invalid`。即：工具栏文档可以显示图片，仍不能执行脚本、
不能发起 fetch/XHR。图标 URL 来自页面，因此只作为 `img.src` 使用，不进入任何授权判断。
`lib.rs` 的 `toolbar_has_no_page_scripts_or_remote_assets_and_sync_escapes_urls`
新增对该行的断言，防止日后被无声放大。

已知限制：http 站点图标在 https 工具栏文档里会被 Chromium 的混合内容策略拦截，
此时落到首字母色块；工具栏的 request context 不持久化 cookie，需要登录态的图标
（少数站点）可能取不到，同样回退。

## 验证

| 命令 | 结果 |
|---|---|
| `cargo check --features native --all-targets` | 通过（Finished dev profile） |
| `cargo test --features native` | 通过：lib 64 passed、其余 2 passed，0 failed |
| `node --test tests/toolbar.test.mjs` | 8 passed / 0 failed（含新增 tile 结构与图标回退断言） |
| `node --test tests/*.mjs` | 14 passed / 1 failed；失败项为 `operator.test.mjs` 的 `inventory lists bounded elements...`，该测试只读 `assets/inventory.js`、`assets/act.js`，两者本次均未修改，属改动前既存失败 |

新增/更新的前端用例：
- 标签用页面声明的 icon，且作为 `IMG` 渲染而不是标记；
- icon 被拒（`javascript:`）时回落到 `origin/favicon.ico`；
- 图片 `error` 后就地换成首字母 badge；
- 收藏项渲染为 `panel-item > form > button.panel-tile > (tile-top[icon,title] + tile-host)`；
- 面板收起再打开复用同一 DOM，不重复挂载。

## 未验证 / 下一步

- 未在真实 CEF 窗口里肉眼验收（需要重新构建 `.app` 并重启 Tbrowser，用户当时正在使用该窗口，
  本轮未擅自替换运行中的 bundle）。等价于「平铺网格的实际列数、图标对齐、长标题截断」
  只有静态推演与 DOM 断言，没有截图证据。
- 设置页「管理收藏夹」列表未加图标（不在本次两处目标内），如需一致可后续跟进。
- 本机 favicon 实际命中率未统计（取决于各站点是否提供 `/favicon.ico` 或声明 icon）。
