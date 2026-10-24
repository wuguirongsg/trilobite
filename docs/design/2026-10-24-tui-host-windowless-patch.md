# 无窗口 Host 补丁提案（TUI 终端界面的前置条件）

状态：**proposed（未应用、未编译验证）**
日期：2026-10-24
关联目标：Trilobite 主智能体 TUI 终端执行界面

## 1. 为什么需要 Host 侧改动

自动目标运行（B 自主轮次）对 `src-tauri/` 的写入被 Host 固定策略门拒绝，实测证据：

```
工具执行错误: goal_action_denied: 固定监督或凭据边界不可由自主目标访问或修改
```

判定实现：`src-tauri/src/companion_policy.rs:141-181`，`protected()` 在
`write && system_source` 时把 `src-tauri/`、`crates/`、`.harness/`、
`sidecar/tests/`、`sidecar/tlb_agent/core/companion_*` 等路径列为固定边界。
这与《Trilobite 自我迭代指南》第 3 节一致：Rust Host 属监督层，不由本地代际自行修改。

同时，仓库现状（已核查）表明**不修改 Host 无法达成 parity**：

| 事实 | 证据 |
| --- | --- |
| Host 没有任何窗口/headless 相关开关 | `grep env::var src-tauri/src/*.rs` 只有 `TRILOBITE_DATA_DIR`、`TLB_CEF_*`、`TLB_BROWSER_TEST_PORT` |
| 主窗口由 `setup_platform_window` 无条件创建（`create=false`，手动建窗） | `src-tauri/src/lib.rs:236-330`，`src-tauri/tauri.conf.json` main.create=false |
| 写文件/编辑全部经 Host，无本地回退 | `sidecar/tlb_agent/tools/files.py:104-128` → `host_client.write_workspace_file*`；无端口时 `host_client.py:13-23` 抛 "Rust host API 未就绪" |
| sidecar 可独立启动（自绑端口并写 `TLB_PORT_FILE`） | `sidecar/main.py:37-66` |
| sidecar 没有 CLI/headless 参数 | Host 无 `env::args` 解析（`grep args() src-tauri/src/*.rs` 无匹配） |

结论：**「不启动 GUI 也能跑主智能体」必须给 Host 一个无窗口启动模式**，这需要一次
用户授权的 Host 修改（在普通对话会话中执行，或由 Host 官方基础版升级承载）。

## 2. 补丁内容（三处，默认关闭、零行为变更）

### 2.1 `src-tauri/src/runtime_mode.rs`

在常量区（`ENV_MANAGED_SOURCE` 之后）新增：

```rust
/// 置位时 Host 以无窗口模式启动：不创建主窗口，只保留 host_api 与 sidecar，
/// 供终端 TUI 客户端接入。默认关闭；关闭时启动路径与既有行为完全一致。
pub const ENV_WINDOWLESS: &str = "TRILOBITE_WINDOWLESS";
```

在 `managed_source_enabled()` 之后新增：

```rust
/// 无窗口模式是否启用（`TRILOBITE_WINDOWLESS`）。默认关闭。
pub fn windowless_enabled() -> bool {
    std::env::var(ENV_WINDOWLESS)
        .map(|value| {
            matches!(
                value.trim().to_ascii_lowercase().as_str(),
                "1" | "true" | "yes"
            )
        })
        .unwrap_or(false)
}
```

`mod tests` 增加一个纯解析用例（不读进程环境，避免测试间竞态）：

```rust
    #[test]
    fn windowless_flag_requires_explicit_truthy_value() {
        for value in ["1", "true", " TRUE ", "yes"] {
            assert!(is_truthy(value), "{value} should enable windowless mode");
        }
        for value in ["", "0", "false", "on", "no"] {
            assert!(!is_truthy(value), "{value} must keep GUI behavior");
        }
    }
```

配套把上面的匹配逻辑提为 `fn is_truthy(value: &str) -> bool`：

```rust
fn is_truthy(value: &str) -> bool {
    matches!(
        value.trim().to_ascii_lowercase().as_str(),
        "1" | "true" | "yes"
    )
}

pub fn windowless_enabled() -> bool {
    std::env::var(ENV_WINDOWLESS)
        .map(|value| is_truthy(&value))
        .unwrap_or(false)
}
```

### 2.2 `src-tauri/src/lib.rs` — 不创建主窗口

`setup_platform_window`（当前第 236 行）函数体第一行插入：

```rust
    // 无窗口模式：不创建主窗口，只保留 host_api 与 sidecar 供终端 TUI 接入。
    // 开关默认关闭；关闭时以下启动路径完全不变。
    if runtime_mode::windowless_enabled() {
        tracing::info!("windowless mode: skip main window creation");
        return Ok(());
    }
```

### 2.3 `src-tauri/src/lib.rs` — 去掉对 main 窗口的裸 unwrap

当前第 567 行：

```rust
            let main_window = app.get_webview_window("main").unwrap();
```

改为（窗口缺失时报可读错误而不是 panic）：

```rust
            let Some(main_window) = app.get_webview_window("main") else {
                return Err(tauri::Error::Io(std::io::Error::new(
                    std::io::ErrorKind::Other,
                    "main window missing after setup_platform_window",
                ))
                .into());
            };
```

### 2.4 `src-tauri/src/lib.rs` — 无窗口模式不被隐式退出请求杀掉

当前第 1018 行起：

```rust
                tauri::RunEvent::ExitRequested { .. } => {
                    let state = app_handle.state::<AppState>();
                    state.runtime.shutdown_sidecar_now();
                    ...
                }
```

改为：

```rust
                tauri::RunEvent::ExitRequested { code, api, .. } => {
                    // 无窗口模式没有窗口可关，平台仍可能发来一次隐式退出请求；
                    // 这不代表用户要退出，先拦下，让 host_api / sidecar 继续服务 TUI。
                    // 显式退出（app.exit / SIGTERM 处理器 / 菜单退出）带 code，不会被拦。
                    if runtime_mode::windowless_enabled() && code.is_none() {
                        tracing::info!("windowless mode: suppress implicit exit request");
                        api.prevent_exit();
                        return;
                    }
                    let state = app_handle.state::<AppState>();
                    state.runtime.shutdown_sidecar_now();
                    state.runtime.shutdown_local_ai_now();
                    app_handle.state::<cef_helper::CefHelperState>().shutdown();
                }
```

`RunEvent::ExitRequested` 的字段已核对为 `{ code: Option<i32>, api: ExitRequestApi }`
（`tauri-2.11.1/src/app.rs:225-232`），`api.prevent_exit()` 为该版本公开 API。

### 2.5（第二阶段，可选）Host 拉起 TUI 并在其退出后退出

第一阶段（2.1–2.4）只解决「能无窗口常驻」。真正的一条命令入口需要 Host 在 sidecar 就绪后
拉起 TUI 子进程，并在子进程退出时 `app.exit(0)`（避免留下孤儿 Host）。要点：

- 拉起时机：`host_api::start` 与 sidecar 端口就绪之后（`lib.rs` 的 sidecar 启动块末尾），
  仅在 `windowless_enabled()` 为真时执行。
- 环境：只需继承现有进程环境；**不需要额外注入 token**——TUI 只与 sidecar 的 loopback 端口
  通信，端口从 `<数据根>/run/instance-receipt.json` 或 `run/sidecar.port` 发现
  （见 `docs/design/2026-10-24-tui-terminal-interface.md` 第 3 节）。
- 退出：`tui_child.wait()` 后调用 `app_handle.exit(0)`；`RunEvent::ExitRequested` 分支已带
  `code.is_some()` 判定，会执行既有 sidecar/local_ai/cef 关停。
- 风险：TUI 崩溃时 Host 也会退出（可接受）；反之若希望 Host 常驻、多个 TUI 客户端附着，
  则不接这一段，改为独立 `tlb-tui` 命令自行发现实例。

## 3. 应用后的验证步骤（必做，本提案未执行）

1. `cargo check`（`src-tauri/`）通过。
2. 默认模式回归：不带 `TRILOBITE_WINDOWLESS` 启动，主窗口正常出现，关闭窗口仍是「隐藏到托盘」。
3. 无窗口模式：`TRILOBITE_DATA_DIR=/tmp/tlb-windowless-probe TRILOBITE_WINDOWLESS=1 <app>`，
   采集四项证据：
   - 进程存活 ≥60s 未退出；
   - host_api 端口可访问、`/health` 200；
   - sidecar 端口文件出现且 `/health` 200；
   - sidecar 进程环境中确有 `TLB_HOST_PORT` / `TLB_HOST_TOKEN`（`ps eww -p <pid>`）。
4. 退出：对 Host 进程发 SIGTERM，确认 sidecar 一并回收、无孤儿进程。

## 4. 已知风险与未验证项

- **Cmd+Q 失效**：无窗口模式下 `code.is_none()` 一律拦截，macOS 的 Cmd+Q / Dock 退出会被忽略；
  设计中的退出途径是终端 Ctrl-C（TUI 收尾）或 SIGTERM。若希望保留 Cmd+Q，需要额外引入
  「显式退出」标记位，本提案不做。
- **托盘与全局快捷键**：补丁不跳过 tray / `Cmd+Shift+Space` 注册，无窗口模式仍会出现菜单栏图标
  并占用全局热键。是否隐藏，待探针观察后再决定（改 `is_candidate` 分支以外需新增判断）。
- **未编译验证**：提案内容未在真实仓库执行（受自主边界限制），第 2.3 节 `else` 分支的
  `tauri::Error::Io(...).into()` 依赖 `Box<dyn Error>` 的既有 `From` 实现，需 `cargo check` 确认。
- **Dock 图标**：macOS 上无窗口运行仍有 Dock 图标，属 Tauri 应用级行为，不在本补丁范围。

## 5. 已否决方案（含理由）

| 方案 | 否决理由 |
| --- | --- |
| TUI 只连 sidecar，绕过 Host | 写文件/编辑/项目作用域/数据库/资产/浏览器操作全部无本地回退，parity 不成立（证据见第 1 节表格） |
| 在 Python 侧重写一套授权与路径校验 | 与 Host 的信任根重复，且 `host_token` 只在内存（`src-tauri/src/state.rs:42-45`），无法自证 |
| 新增独立 headless Rust bin | 落在 `src-tauri/` 或 `crates/`，同属固定边界；且需复制 host_api 全部路由 |
| 用 `--hidden` 启动现有 GUI 后自行隐藏窗口 | Host 无 CLI 解析，窗口仍会创建，违反「不启动 GUI 界面」 |
