# 地址栏自动收起（experimental）

## implemented

- 标签栏始终保持 40px。地址导航行按原生窗口内的向下滚轮/触控板事件收起，网页可用高度增加 52px。
- 鼠标回到顶部（标签栏及下缘 6px）展开，离开后等待 450ms 再收起；180ms 三次 ease-out 高度动画可中途反向，并遵守 macOS 减少动态效果设置。
- 内置首页始终展开。导航和切换标签恢复展开，直到再次向下滚动。
- 工具栏持有键盘焦点或原生菜单打开期间保持展开。正文 PageDown、向下键、空格可触发；编辑框内的按键不触发。
- 保留现有原生 BoxLayout，通过改变工具栏高度扩大正文区域；没有使用 CEF Overlay，也没有注入网站滚动监听/页面可调用桥。

## 验证

- 纯 Rust 52 passed，包括悬停离开计时、重新进入取消、首页、输入焦点、菜单保护、导航重置。
- 工具栏与快照 JS 8 passed；bins 严格 Clippy、构建及重打包通过。
- `scripts/probe-autohide-ui.py` 配合 `native-ui-events.swift`，在隔离 Profile/本地测试页中完整通过系统 HID 滚轮、顶部悬停、编辑草稿保护、标签切换、收起后关闭/stop/exit 0；使用 CDP 查询真实内容页与工具栏尺寸和截图。最终日志目录 `tlb-cef-tab-ui-ipswhfu7`。此前自动审批额度限制已恢复，本条取代中断的分段证据。
- 原生键盘在一次分段运行中验证了 PageDown 收起与编辑框保护，但合成事件投递重复运行不稳定；最终默认脚本已移除键盘与菜单合成操作，真实键盘/菜单保持待人工确认。
- 展开时正文高度 668px、收起后 720px；顶部标签栏高度保持 40px。
- 原生菜单的合成事件关闭测试未作为自动通过证据；菜单 pin 有纯状态测试，真实交互另行记录。
- 脚本只会在测试进程自身窗口位于最前时投递 OS 事件；需要可见 macOS 会话、Swift 编译器和 Post Event 权限。macOS 功能键必须携带对应 Unicode/Fn 标志，不能把缺字符的合成按键当成产品失败。
- 首页和工具栏都是 data URL，CDP 目标选择必须按标题区分，不可仅按 URL scheme 选择。

本轮不改变 features passes。Agent/CDP 程序化滚动与网站脚本滚动不作为人为自动隐藏触发信号；页面自身脚本不能隐藏宿主地址栏。

本地截图：`output/playwright/cef-autohide-collapsed.png`、`cef-autohide-revealed.png`（忽略产物）。
