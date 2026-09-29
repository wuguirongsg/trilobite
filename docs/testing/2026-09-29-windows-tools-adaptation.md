# Windows 工具适配验证

计划：`docs/design/2026-09-29-windows-tools-adaptation-plan.md`。改造前基线：`docs/testing/2026-09-29-windows-agent-tools-audit.md`。本文件记录已实施的代码与实际证据，不替代 features.json。

## W01 · Shell 执行（implemented）

两个工具共用异步执行器：Windows 每条命令独立 Job Object，Python 启动门先等待输入，绑定成功后才执行 shell 命令；失败时停止启动门而不执行命令。默认 Windows cmd.exe / POSIX /bin/sh，工具说明与结果暴露 Shell；PowerShell 经显式调用使用。取消、超时和正常退出均清理该命令后代，不关闭 sidecar 的宿主 Job。参照 [Microsoft Job Objects](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects) 的继承及关闭语义，支持宿主已有 Job 时的嵌套。

stdout/stderr 合并后流式读取，最多保留输出上限的四倍字节，超额继续排空；返回有界正文、截断说明与真实退出码。优先 UTF-8，兼容 UTF-16 与 Windows ANSI code page，不依赖 Python 的 UTF-8 模式。取消仍抛 CancelledError，不伪装成工具成功。

原生 Windows、项目 Python 3.11.15、隔离测试目录执行：

```text
python -m pytest tests/test_shell_exec.py tests/test_tools_catalog.py tests/test_project_tools_builder.py -q --tb=short -p no:cacheprovider
```

覆盖两工具取消真实父/子进程、超时清理、正常退出清理后台后代、父测试进程仍存活及下一条命令可运行；中文/空格路径、UTF-8 emoji 与 GBK 中文、非零退出码、3MB 输出排空/截断、Job 绑定失败不执行。最终结果 **29 passed**，包含 Python UTF-8 模式下本机 code page 回归。

仍待验：真实 Tauri ChatRun 取消与宿主 Job 嵌套端到端、macOS 实机与 CI（W14）。这些不由 Windows 单机结果宣告完成。
