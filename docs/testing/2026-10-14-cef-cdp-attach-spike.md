# Spike：Playwright 能否经 CDP 驱动内嵌 CEF —— 结论「能」

状态：**spike 通过（2026-10-14）**，实验性，尚未进入产品路径。
关联需求：REQ-92。相关决策：[2026-10-12 迁移建议](../design/2026-10-12-chromium-browser-migration.md)（其中「不预设可连接」一条由本次实验修正）。
脚本：`experiments/cef-browser/scripts/spike-cdp-attach.py`（可重复运行，结束时终止自己启动的探针）。

## 一、结论

1. **技术可行。** CEF 暴露完整 CDP 端点：`Chrome/154.0.8037.98`、`Protocol-Version 1.3`、带 `webSocketDebuggerUrl`；`playwright.chromium.connect_over_cdp` **连接成功**。
2. **能真实操作页面。** Playwright 高层 API 在内容页上 `fill` + `click` 触发了页面自身的 `onclick`，并用 `inner_text` 读回了结果——这是"真的点到了"，不是"协议接受了命令"。
3. **连截图都能用。** `page.screenshot()` 返回 107,608 字节（我们仍不把它用作显示通道，但说明视觉通道存在）。
4. **但有一个上线前必须解决的前提**：这个端口把**可信 UI 也一起暴露了**（见第三节）。单进程直开 CDP 目前是**不可接受**的。

## 二、方法

以 `TLB_CEF_DEBUG_PORT=<随机空闲端口>` 启动 bundled 探针（独立数据根 `/tmp/trilobite-cef-spike`，不触碰用户现有 profile 与登录态），随后测量：CDP 可达性、目标枚举、绑定地址、Playwright 连接、CDP 域覆盖、真实交互。

开关本身：`experiments/cef-browser/src/main.rs` 新增 env 门控 `TLB_CEF_DEBUG_PORT`（未设置即 0 = 关闭；仍然拒绝一切命令行开关、`command_line_args_disabled: 1`）。

## 三、证据

**1) CDP 端点**

```
Browser: Chrome/154.0.8037.98
Protocol-Version: 1.3
webSocketDebuggerUrl: ws://127.0.0.1:49380/devtools/browser/16990bab-...
```

**2) 绑定地址 — 仅 loopback（好消息）**

```
trilobite 77058 wuguirong 43u IPv4 ... TCP 127.0.0.1:49380 (LISTEN)
```

**3) 目标枚举 — 可信 UI 泄露（坏消息）**

```
type=page  url='data:text/html;charset=utf-8;base64,...'  <- 工具栏（form-action trilobite-chrome.invalid）
type=page  url='data:text/html;base64,...'                <- 内容页（标题「手动浏览测试页」）
type=page  url='data:text/html;charset=utf-8;base64,...'  <- 右栏聊天面板（form-action trilobite-chat.invalid）
-> total targets: 3
```

也就是说：**开启端口后，右栏「可信 UI 面板」与工具栏都在同一个 CDP 端点上**。而 CDP 没有鉴权，只靠 loopback 隔离；本机任何进程都能连上并驱动它们——包括那个握着聊天 IPC 管道的面板。这与「可信 UI 与外站隔离」的既定边界直接冲突。

**4) CDP 域 + Playwright 高层 API（全部通过）**

| 检查 | 结果 |
|---|---|
| `connect_over_cdp` | OK（browser.version=154.0.8037.98） |
| `Target.getTargets` | 3 |
| `DOM.getDocument` | `#document` |
| `Runtime.evaluate` | `1+1 → 2` |
| `Page.navigate` | 返回 frameId |
| `Input.dispatchMouseEvent` | `{}`（接受） |
| `page.evaluate` | 读到页面标题 |
| `page.inner_text` | 读到页面文本 |
| `page.goto` | 未抛错（`data:` URL 无网络响应，返回 None） |

**5) 真实交互（决定性的那一组）**

```
fill #query   -> 测试咖啡杯
click button  -> 按钮点击成功。输入内容仅留在当前网页，未提交。
wheel 300     -> scrollY = 0
screenshot    -> 107608 bytes
```

`click button` 后读到的正是测试页 `onclick` 写入 `#result` 的文案，证明**事件真实派发到了 DOM**。

## 四、未验证 / 限制（不要过度解读）

- 只测了 5 个 CDP 域与高层 API；**未测** iframe、Shadow DOM、多标签、下载/上传、文件选择、权限弹窗；`page.route`（网络拦截）经 CDP 本来就不支持。
- `wheel` 未观察到滚动 —— 测试页太短，**不能据此判断滚动不可用**。
- 启动日志有两条 `NOTREACHED hit. Observers can only be added once!`（`base/observer_list.h`），未定位来源，未见功能影响。
- 仅在 **macOS + 本机 CEF 154** 验证；沙箱开启状态、Windows、长时跑稳定性均未验。
- **未测**第三方本机进程能否连上（= CDP 无鉴权的真实暴露面）。
- 端口是进程级的：一次只覆盖该 CEF 进程内的全部 browser。

## 五、分支与下一步

- **走 E（复用 Playwright/CDP）** → 前置任务变成明确的架构项：**把内容页与可信 UI 拆到不同浏览器进程**（或把工具栏/聊天面板移出 CEF 进程），使 CDP 端点只覆盖不可信内容。在此之前不放行。
- **走 D1（CEF 原生驱动 + 只移植大脑）** → 本 `TLB_CEF_DEBUG_PORT` 门控应回退，仅保留为开发期测试工具。
- 无论走哪条，**这个 spike 脚本本身都是资产**：它给了我们一套可自动化的浏览器端到端测试手段。
