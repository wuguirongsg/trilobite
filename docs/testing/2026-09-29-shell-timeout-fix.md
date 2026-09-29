# Shell 执行超时与失败状态修复

日期：2026-09-29。阶段：VERIFY → FIX。代码提交：`88df8d1`。

状态：implemented；原生 Windows 与聊天事件/前端回归通过。当前已运行的 sidecar 需要重新启动后使用新代码；未进行真实 Cargo 构建、桌面端到端或 macOS 实机验收。

## 用户反馈与原因

截图中 Agent 为绕过固定 30 秒限制，使用 `start /B cmd /c "cargo check ... > %TEMP%\tlb-cargo-check.log 2>&1" && echo cargo-check-started`。工具仍在 30 秒超时并终止进程树，卡片却显示“已完成”。

1. 上一批 W01 保留了工作区工具固定 30 秒、全局工具固定 60 秒的时限，无法让调用者为正常编译/测试选择更长预算。
2. Windows 每次调用的私有 Job 会监管后代进程。`start /B` 只是不创建新窗口，不能获得独立于本次工具调用的生命周期；后代还可能继承输出管道，外层 shell 退出后读取仍在等待 EOF。清理整个进程树是预期边界，后台绕过时限不是可行工作流。
3. runner 将超时作为普通字符串返回，聊天执行器对返回值一律发送 `ok=true`，使前端把失败卡片渲染成已完成。

## 实施行为

- `shell_exec` 与 `shell_exec_global` 都增加 `timeout_seconds`：默认 120 秒，整数范围 1–600；工具 schema 与说明对 Agent 可见。长耗时构建/测试可直接选择 600 秒。
- 工具说明明确直接执行并等待结果；结束、超时和取消都会清理后代，不支持通过 `start /B`、`nohup` 或 `Start-Process` 保留持久后台服务。
- 超时与非零退出返回显式失败。超时包含 `timed_out=true`、实际预算、已终止进程树说明及有界的超时前 stdout/stderr。
- 进程树终止后等待输出 EOF/关闭 stdin，修复外层已退出但后代持有管道时 Proactor transport 在事件循环结束后才销毁的问题。
- shell 工具成功与否依据执行器的退出元数据，避免 stdout 中任意“错误/取消”字样误判。超时优先判失败，即使外层 shell 的退出码为 0。
- 普通和授权两个聊天执行分支都依据 shell 结果发送 `tool_end.ok`；既有前端已支持 `ok=false`，无需修改界面实现。其他工具的聊天状态行为保留。

工作区示例（路径有空格时应正确引用）：

```json
{
  "command": "cargo check --manifest-path src-tauri/Cargo.toml",
  "purpose": "验证 Rust 编译",
  "timeout_seconds": 600
}
```

这是前台受管执行；如 600 秒仍不足，应拆分检查或另行设计可查询、可取消的任务协议，不绕过进程监管。本次未实现长期后台任务 API。

## 验证证据

- 原生 Windows Python 回归：**217 passed**（62.38 秒）。覆盖 shell runner、授权分类、可信根、执行账本、实际聊天 SSE、取消/运行监督、工具目录/项目工具、进化生命周期、内部 Agent 与语音旁白。
- 实际前台脚本运行 31 秒、预算 45 秒后成功返回，证明不再触发旧 30 秒上限；这是受控脚本，不等同于 Cargo 构建成功。
- 两个 shell 工具均实测 1 秒超时与 5 秒完成；schema 验证默认值/600 秒上限与非法参数不启动命令。
- 实测截图同类 `start /B cmd /c ... && echo build-started`：超时保留启动输出，后代停止；独立复现中日志只含开始标记，没有执行完成标记，修复后无事件循环关闭时的未关闭 transport 警告。
- 实际聊天 SSE generator 在模拟工具/LLM 下测试工作区与授权全局工具：超时/非零退出 `ok=false`，退出 0 `ok=true`，成功日志中含取消字样仍为成功。
- 前端 `chatRunClient.test.ts`：**15 passed**，含 `tool_end.ok=false` → error 的既有回归。首次执行因已安装 `expect-type@1.3.0` 缺 `branding.js`/`overloads.js` 未收集测试；从实际 pnpm store 按 SHA-512 校验恢复两个缺失文件后通过，未修改锁文件或依赖版本。
- `git diff --check` 通过。功能账本未改；该修复补充 W01 实施，不新增验收已完成声明。

当前桌面进程尚未重新加载；旧事件卡片不会被本次代码变更重写。后续仍按 Windows 适配计划执行 W05 路径/可信根、W06 脚本搜索/编码、W07 下载工具。
