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

组合回归另补：真实 Windows 宿主 Job → Python sidecar 同类进程 → 独立命令 Job，超时清理后代且宿主正常返回；显式 PowerShell UTF-8/emoji/非零退出，以及 cmd /u 长中文输出通过。启动门和宿主都在测试目录内，并非真实 Tauri 应用。

仍待验：真实 Tauri ChatRun 取消端到端、macOS 实机与 CI（W14）。这些不由 Windows 单机结果宣告完成。

## W02 · 免授权判定（implemented）

保留现有策略，改为每段都满足只读条件才全局免授权；可信根内每段只能为项目脚本或已识别的只读命令。Windows 路径不按 POSIX shlex 解码，识别可执行后缀与简单 cmd/PowerShell 只读命令；嵌套 Shell、变量/延迟展开、命令替换、分组及无法识别的语法要求授权。POSIX 单引号和 Windows 单引号语义分别处理。

补齐 git 列举/变更子命令、find/fd/rg 外部执行参数、env/time 包装执行、Windows date 设置日期，以及 `/dev/null.evil` / `NUL.txt` 不能冒充丢弃输出等边界。仍是启发式权限策略，不是 OS 沙箱，项目脚本内部副作用仍由既有可信根授权负责。

原生 Windows：`test_shell_policy.py test_trusted_roots.py test_inner_agent.py test_tools_catalog.py` **97 passed**；包括 Agent `_tool_needs_auth` 实际入口。危险命令只做字符串分类，没有执行删除等动作。一次沙箱运行遭 pytest 临时目录 ACL 拒绝，换新目录原生执行获得上述有效结果；这不是产品授权故障。

最终复核补上重定向必须从独立 token 开始，不能把 `echo2>&1` 截为 `echo`；`.cmd/.bat` 即使名字像只读工具也不全局免授权，`pnpm.cmd` 等已识别项目脚本仍只在可信根内免授权。对应 5 个边界例包含在最终组合回归。

## W03 · Worker UTF-8（implemented）

同步/异步 worker 统一 `-X utf8` 与独立 `PYTHONIOENCODING=utf-8` 子环境；同步父端显式 UTF-8 编码，异步 JSON 载荷显式 UTF-8 字节。沙箱与求解器探测入口另行固定标准流编码，直接以 cp936 启动也不会改变协议。未改变父 sidecar 的全局 locale。

原生 Windows：`test_async_exec.py test_solver_worker_client.py test_solver_install.py -k "not test_start_z3_job_completes"` **12 passed，1 deselected**。真实同步/异步中文 emoji 代码、输出、错误，cp936 下直接启动 worker、探测诊断、杀任务与硬超时通过。探测测试仅替换探测结果以验证输出编码，不宣称可选求解器可用；本机未装 Z3，求解完成验收明确排除。

## W04 · 文件换行/BOM（implemented）

多行参数的 LF/CRLF 等价匹配只寻找原文区间，不整体规范化文件；替换片段使用匹配区间的换行（没有换行时采用文件主要换行），未选区间逐字保留。插入使用相同匹配方式；追加不再删除原尾部换行，按需补段落间隔。UTF-8 BOM 在读取展示时去除、保存时保留，原始字节 hash 包含 BOM/CRLF，歧义仍拒绝。覆盖与局部编辑遇到其他编码/NUL 二进制文本时拒绝，force 不充当隐式转码。

原生 Windows：`test_files.py test_files_eol.py test_files_trusted_roots.py test_notes_read_edit.py test_file_diff_display.py test_run_workspace_context.py` **107 passed**。包含中文/空格文件路径、字节级 BOM/CRLF/LF/混合换行、替换/插入/追加、陈旧 hash、歧义、非 UTF-8 拒写和展示 diff。Host 路由由测试模拟为 UTF-8 字节写入；未宣称已做 Tauri 端到端。

本机 `.venv` 从本地 uv 缓存补齐锁文件已有的 `pathspec==1.1.1`，没有修改依赖声明/锁文件；改造前失败的 gitignore 搜索回归恢复通过。W06 仍须完成 Windows 扩展名/编码策略及缺依赖诊断。

## 最终组合回归与限制

四组相关测试及既有 device_capture、tools_catalog、project_tools_builder、tool_execution、research_agent_dsml、evolution_lifecycle、inner_agent、false_tool_limit、max_tool_rounds：**303 passed，1 deselected（29.35s）**。设备测试使用 mock，不访问真实屏幕/摄像头；排除项仅为本机未安装 Z3 的求解完成测试。使用新的 `.harness/tmp/win-tools-integrated-20260929-02` 隔离目录、禁用 pytest cache 与 Python bytecode；临时数据不写入真实用户根。

功能账本校验：原有 145 项完全保留，新增 14 项无重复 id/缺失依赖，只有本轮四项 P0 为 true；10 项后续适配和原 `feat-runtime-node-windows` 继续 false。

当前未执行 macOS CI、真实 Tauri ChatRun/设备/工具链/干净机器分发验收。Python 工具代码已提交，当前应用需重启或重新应用 sidecar 源码运行时后加载；没有自动重启现有应用进程。
