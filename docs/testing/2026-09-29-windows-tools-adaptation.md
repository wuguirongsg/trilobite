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

## W02 · 免授权判定（implemented）

保留现有策略，改为每段都满足只读条件才全局免授权；可信根内每段只能为项目脚本或已识别的只读命令。Windows 路径不按 POSIX shlex 解码，识别可执行后缀与简单 cmd/PowerShell 只读命令；嵌套 Shell、变量/延迟展开、命令替换、分组及无法识别的语法要求授权。POSIX 单引号和 Windows 单引号语义分别处理。

补齐 git 列举/变更子命令、find/fd/rg 外部执行参数、env/time 包装执行、Windows date 设置日期，以及 `/dev/null.evil` / `NUL.txt` 不能冒充丢弃输出等边界。仍是启发式权限策略，不是 OS 沙箱，项目脚本内部副作用仍由既有可信根授权负责。

原生 Windows：`test_shell_policy.py test_trusted_roots.py test_inner_agent.py test_tools_catalog.py` **97 passed**；包括 Agent `_tool_needs_auth` 实际入口。危险命令只做字符串分类，没有执行删除等动作。一次沙箱运行遭 pytest 临时目录 ACL 拒绝，换新目录原生执行获得上述有效结果；这不是产品授权故障。

## W03 · Worker UTF-8（implemented）

同步/异步 worker 统一 `-X utf8` 与独立 `PYTHONIOENCODING=utf-8` 子环境；同步父端显式 UTF-8 编码，异步 JSON 载荷显式 UTF-8 字节。沙箱与求解器探测入口另行固定标准流编码，直接以 cp936 启动也不会改变协议。未改变父 sidecar 的全局 locale。

原生 Windows：`test_async_exec.py test_solver_worker_client.py test_solver_install.py -k "not test_start_z3_job_completes"` **12 passed，1 deselected**。真实同步/异步中文 emoji 代码、输出、错误，cp936 下直接启动 worker、探测诊断、杀任务与硬超时通过。探测测试仅替换探测结果以验证输出编码，不宣称可选求解器可用；本机未装 Z3，求解完成验收明确排除。
