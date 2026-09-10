# ADR：UI 代际使用自定义协议加载，并收紧 IPC 授权

- 日期：2026-09-10
- 状态：Accepted（Phase 2 implemented）
- 关联：`2026-09-10-source-driven-ui-sidecar-runtime.md`、`docs/design/2026-09-10-rust-foundation-source-runtime-refactor.md`

## 问题

Phase 0 让 source runtime 的 UI 跑在 `http://127.0.0.1:<随机端口>`，并在 `scripts/build-source-host.mjs` 注入 `source-runtime-loopback` capability：`remote.urls: ["http://127.0.0.1:*","http://localhost:*"]`。窗口 `on_navigation` 虽锁定启动 origin，但 IPC 授权范围仍是"任意 loopback 页面"，本机其它 HTTP 服务可借用 Tauri IPC。同时 active UI 仍由编译期 `frontendDist`/Vite 决定，缺少外部 generation `dist` 的加载与切换。

## 决策 1：用自定义协议服务 generation dist

采用 Host 注册的每实例自定义协议（如 `trilobite-ui://<nonce>/...`）从 `active generation/ui/dist` 读取并服务 UI：

- 自定义协议是 app 自注册的本地可信 origin，用普通 `local: true` capability 即可 `invoke`，**不需要 `remote` 授权**；
- 只有本 Host 进程能应答该 scheme，且 nonce 每实例唯一，本机其它 HTTP 服务无法冒充；
- 协议处理器负责防路径逃逸、正确 MIME、SPA fallback。

否决"保留 loopback + 每 command 加 token"：Tauri 的 `remote.urls` 是构建期静态，无法收窄到随机端口/nonce；而 Tauri v2 没有全局 invoke 中间件，给数百个 command 加校验既改动大又容易漏，授权面仍然存在。

## 决策 2：Vite 仅作显式开发模式

自定义协议只能服务静态文件，无 HMR。为保留 candidate 快速迭代：

- active/promoted generation 一律使用构建好的 `dist`，经自定义协议加载；
- `candidate → previous-good → baseline` 的晋升/回退路径**绝不**经过 Vite；
- Vite + HMR 保留为显式开发开关（`--dev-ui` 或专门 feature），标注 experimental/untrusted，仅用于人工/开发预览，继续使用既有的 loopback remote 授权但不进入晋升路径。

待 UI-only build 足够快后，再评估彻底移除 Vite 开发入口。

## 后果

- 正式/晋升路径不再给 loopback 开 IPC 授权，"本机其它服务借权限"被消除；
- 需要实现：自定义协议文件服务、generation 指针持久化与校验、UI-only build 与原子切换/回退、移除 `source-runtime-loopback` 的 broad 授权并把 Vite 模式显式化；
- 仍不是"零构建"：UI 变更需 UI-only build，但不触发 Cargo。

## 对应功能

- `feat-runtime-ui-custom-protocol`（决策 1）
- `feat-runtime-generation-pointer`
- `feat-runtime-ui-build-switch`（决策 2）
- `feat-runtime-ui-auth-tighten`（决策 1 + 2）
