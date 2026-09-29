# 自我改进误杀宿主修复验证

日期：2026-09-29。阶段：BUILD/FIX。

状态：**implemented：显式进程终止误操作防护和自身源码构建输出隔离**。原生 Windows 回归通过；完整自我改进 Tauri 实机与 macOS 验收尚未进行。**planned：OS 权限隔离、稳定 broker 和所有任意代码入口覆盖**。本次不新增 feature，不改 passes。

## 修复

- 两个 shell 工具共有的 run_shell 在创建 Job/命令进程、创建构建目录之前检查可识别的进程终止操作。原始 taskkill cargo/rustc 命令、绝对可执行路径、复合命令、cmd/PowerShell/sh 包裹、PowerShell 编码命令、常见 Stop-Process 别名、显式 .Kill()/WMIC/CIM 终止均可识别。
- 搜索或 echo 中引用这些名字继续可用，不把“字符串包含 kill”一律当作进程操作。检查是有限的语法识别，不分析任意脚本、变量间接调用、外部程序或 Python ctypes，不声称 OS 沙箱。
- 拒绝返回 `执行错误: policy=process_termination blocked=true`，工具账本及普通/授权聊天分支据此发送 `tool_end.ok=false`；Agent 得到取消由运行时处理、等待锁或独立目录构建的提示。
- 标准 JSONL 日志增加 `shell_process_termination_blocked` 审计事件。日志只含识别出的操作名，不重复写入原始命令与其中的秘密。
- cwd 处于宿主注入的 TLB_SOURCE_ROOT 内时，子进程环境的 CARGO_TARGET_DIR、CARGO_BUILD_BUILD_DIR 指向绝对 `<data_root>/builds/<generation>/cargo-target` 和 `cargo-build`。数据根使用现有 canonical resolver；空代际为 baseline，非安全路径段的代际标识使用 hash。父环境不变，其他工作区不重定向。
- 返回元数据附实际 cargo_target_dir，便于 Agent 找产物。工具描述提醒不要覆盖构建目录或杀进程清锁。两个工具继续共用原 Job/进程组超时、取消和结束清理，不增加任意 PID 终止工具。

## 验证

原生 Windows 最终回归：**178 passed，106.63 秒**。覆盖：

- 原始两次误杀命令及变体在模拟进程创建入口之前拒绝，两个 shell 工具一致；拒绝后可继续运行正常 echo。
- 实际子进程获得两个独立绝对 Cargo 目录，父环境保留原值；中文/空格路径、其他工作区、代际分离、非法代际路径与相对数据根错误；拒绝时不创建构建目录。
- 原生离线 Cargo 1.95.0 小工程：启动一个持续运行的 Rust 模拟宿主，由测试私有 Job 管理；另经 shell runner 完成 cargo check，验证独立目录生成 rmeta、原宿主仍存活，最后仅关闭测试 Job 清理。该测试不重放全局 taskkill，不终止真实 Tauri 宿主。
- 既有超时、取消、后台后代正常结束清理、Windows 嵌套 Job、输出编码/上限与 31 秒前台执行回归；工具账本、运行取消/监督、日志回归；普通和授权聊天分支拒绝结果 `ok=false`。
- git diff --check 通过。沙箱内首次 pytest 因已知临时目录 ACL WinError 5 未能运行；换新目录原生验证通过，未将沙箱错误归因于产品。

最终命令（在 sidecar 下，固定 UTF-8 输出并禁用 bytecode）：

```text
.venv/Scripts/python.exe -m pytest tests/test_shell_process_protection.py tests/test_shell_exec.py tests/test_shell_tool_status.py tests/test_shell_policy.py tests/test_tool_execution.py tests/test_run_cancellation.py tests/test_chat_run_supervisor.py tests/test_observability.py -q -p no:cacheprovider --basetemp=../.harness/tmp/process-protection-native-3
```

## 生效与限制

重启应用/sidecar 后才加载本次 Python 模块；可以继续使用原 no-watch 启动命令。之后用正常多步自我改进任务验证编辑→构建→继续对话；不要对真实宿主重放全局终止命令。

独立目录增加磁盘占用与首次构建时间；共享 Cargo registry 缓存仍可能等待锁，按已有超时诊断处理。命令自己显式覆盖 Cargo 环境或 CLI 参数不受本次权限限制。代码可被进化任务改写及任意脚本的 OS 权限边界仍按防护设计第三阶段处理。

方案：[分阶段防护设计](../design/2026-09-29-self-host-process-protection.md)。原因：[退出诊断](2026-09-29-dev-process-exit.md)。
