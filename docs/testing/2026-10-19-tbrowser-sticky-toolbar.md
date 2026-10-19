# Tbrowser 地址栏：粘滞显示（2026-10-19，experimental，REQ-116）

## 现象

地址栏在页面下滚后收起。鼠标移入顶部触发条会显示，但指针离开后 450ms 又自动收起。
网站自带固定顶栏时这会形成抖动：用户移向站点操作栏 → 地址栏弹出 → 继续操作 → 地址栏收回，
视口高度反复变化，顶部元素被遮挡又露出。

## 行为变更

`experiments/cef-browser/src/toolbar_visibility.rs` 新增 `sticky` 状态：

- 任何一次显式唤出（顶部触发条 hover、工具栏输入框聚焦、原生菜单打开）→ `sticky = true`。
- sticky 期间指针离开不再启动 450ms 延迟隐藏，地址栏保持可见。
- 只有显式向下滚动才收起：滚轮 `scrollingDeltaY < 0`、PageDown/方向键下/空格（`scroll_down()` 会清除 sticky）。
- 滚动在同一个 tick 内优先于 hover，因此鼠标停在顶部触发条里滚动也会收起。
- 内部页（home、`data:`、`tbrowser://`）行为不变，始终显示。
- 收起后再次 hover 可重新唤出并再次保持。

`hide_at` 延迟路径保留为兜底，但正常路径已不再由 hover 离开触发。

## 验证

- `cd experiments/cef-browser && cargo test --locked --no-default-features`：55 passed
  - `reveal_survives_the_pointer_leaving_until_the_next_scroll`
  - `home_pages_focus_and_the_native_menu_keep_the_controls_open`
  - `a_scroll_collapses_even_while_the_pointer_is_in_the_reveal_strip`
- `./scripts/tbrowser-build.sh`：重新编译、打包、签名校验通过，稳定副本已刷新

## 未验证

- 真实站点（含固定顶栏）上的手动操作手感；需要用户在有头窗口里实测鼠标移动与滚动。
- 触控板惯性滚动下的收起时机（沿用既有 `scrollingDeltaY < -0.5` 判定，未改）。
