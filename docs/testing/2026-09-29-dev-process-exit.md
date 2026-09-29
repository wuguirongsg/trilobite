# Windows 开发进程退出排查

日期：2026-09-29。阶段：VERIFY。状态：最近两次自我改进中断的直接触发命令已定位，退出码已独立复现；运行时防护待实施。未修改运行代码或 features 状态。

## 直接原因

用户确认用 `pnpm tauri dev --no-watch --config src-tauri/tauri.no-watch.conf.json` 启动后，让应用智能体修改自身源码。只读检查运行账本 `C:\Users\Administrator\.trilobite-dev\trilobite-chat\runs.db` 得到：

| 时间 | run | 最后一个事件 |
| --- | --- | --- |
| 16:34:14.991 | `b591806c-fdf8-4ba3-824b-704c19b6dd7d` | seq=6377，shell_exec：`taskkill /F /IM cargo.exe /T & cargo check --manifest-path E:\code\trilobite\src-tauri\Cargo.toml ...` |
| 17:23:42.660 | `7923a1c4-e51c-42a3-b0d1-1e99e2c7077c` | seq=1211，shell_exec：PowerShell 内先 `taskkill /F /IM cargo.exe /T`，再 `taskkill /F /IM rustc.exe /T`，最后计划运行 cargo check，timeout_seconds=600 |

两次均没有对应 tool_end/done。最近一次 17:23:02 的只读工具结果还记录到存活 cargo PID=28160；17:23:42 的命令 purpose 是“清理占用构建锁的 cargo 进程后前台执行 cargo check 验证 Rust 改动”。

`/IM cargo.exe` 按名称选中 cargo，`/F` 强制结束，`/T` 连其后代一起结束；Tauri dev 正是经 cargo run 启动应用宿主。该清理命令因而把承载智能体自身的宿主也杀掉，sidecar 随宿主 Job 关闭，Tauri 再清理 Vite。这是最近两次中断的直接原因。未主动重放这个全局 taskkill 命令。

当前按命令私有 Job 的清理只限定工具运行结束时的后代回收范围，不能阻止命令主动终止任意其他进程。需保护宿主、侧车及其启动祖先，避免按全局进程名称清理开发工具；后续防护不能仅依赖提示词。该防护为 planned。

## 已验证

- 用户输出为 `ui dev:no-watch` 的 `Exit status 4294967295`，外层 pnpm 报 `ELIFECYCLE`。该数值为 `0xFFFFFFFF`，有符号表示为 `-1`，不能仅凭它认定 Vite 崩溃。
- 本仓 `ui/vite.config.ts` 的 no-watch 模式同时设置 `server.hmr=false` 和 `server.watch=null`；启动入口为 `scripts/启动命令.txt`，Tauri 的覆盖配置通过 beforeDevCommand 启动 Vite。
- 安装的 Tauri CLI 为 2.10.1，Vite 为 5.4.21。对应官方源码 `on_app_exit` 在 no-watch 模式下调用 `kill_before_dev_process`，Windows 清理用 PowerShell `Stop-Process` 递归终止 beforeDevCommand 的后代。
- 17:29:00 原生执行 `pnpm --filter ui dev:no-watch` 成功监听 31420；首页和 `/src/main.tsx` HTTP 200。17:30:05 仍响应 200，随后核对此次测试 Vite PID/命令行并用 `Stop-Process -Force` 终止，只清理测试进程。pnpm 随即输出与用户相同的 `Exit status 4294967295`，测试会话退出 1，端口已释放。
- 沙箱内首次启动遇到 esbuild `spawn EPERM`，原生启动成功；该沙箱限制不属于用户原始故障。

## 原始实例附加证据

数据根 `C:\Users\Administrator\.trilobite-dev`：最近宿主 17:20:46 启动、sidecar 17:20:49 就绪；receipt 的 host_pid=18924、sidecar pid=17596。侧车日志到 17:23:39 仍有正常健康请求，检查时宿主、侧车、Vite 均不在运行。现有宿主日志未找到对应 panic/error，Windows Application 的 1000/1001 事件未找到相关应用崩溃，与 17:23:42 强制结束进程相符。

范围限制：本次定位最近两次中断，不据此归因所有历史退出。短时独立 Vite 测试不代表长期稳定性验收。

## 后续修复方向（planned）

构建锁等待不能用 `taskkill /IM cargo.exe /T` 处理。只终止本次工具明确创建且仍归其所有的构建 PID/进程树；保护运行宿主及祖先进程。修复后须原生验证 Cargo 构建锁场景、主应用继续存活与已有超时/取消清理，不能以提示词更新代替运行时验收。

官方版本源码：[Tauri CLI 2.10.1 dev.rs](https://github.com/tauri-apps/tauri/blob/tauri-cli-v2.10.1/crates/tauri-cli/src/dev.rs#L302)。

命令语义：[Microsoft taskkill 文档](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/taskkill)。
