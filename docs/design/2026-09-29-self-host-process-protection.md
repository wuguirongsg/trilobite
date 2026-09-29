# 自我改进时的宿主进程防护

日期：2026-09-29。状态：用户后续授权实施最小修复，**implemented：显式误操作防护、取消沿用运行时、自身源码 Cargo 输出隔离**；原生 Windows 178 项回归通过。**planned：OS 权限隔离与稳定 broker**。完整 Tauri 自我改进/macOS 实机仍待验收，features 未改。证据见 `docs/testing/2026-09-29-self-host-process-protection.md`。

## 问题与现状（implemented）

最近两次任务为了清 Cargo 构建锁执行 `taskkill /F /IM cargo.exe /T`，杀掉 cargo run 的宿主后代，任务账本停在 tool_start。证据见 `docs/testing/2026-09-29-dev-process-exit.md`。

修复前 `tools/advanced.py` 的 shell_exec 和 shell_exec_global 共用 run_shell，但高危列表不包含本次命令。现已在共享执行层识别并拒绝显式进程终止。`tools/shell_runtime.py` 的私有 Windows Job 管超时、取消和收尾；它不限制命令主动终止其他进程。`core/shell_policy.py` 是免授权分类，源码已明确不是沙箱。用户允许命令执行也不代表该命令可以破坏运行智能体所需的宿主。

`scripts/run-source-runtime.mjs` 已可直接启动预构建宿主；源运行能力不能被当作完整进程权限隔离。提示词约束和 Git worktree 同样不提供 OS 进程访问隔离。

## 推荐顺序

### 1. 最小误操作防护（implemented；非 OS 隔离）

- 在两个 shell 工具共同的执行入口、真正创建命令进程前做一致检查，覆盖原始命令及可识别的 cmd/PowerShell 包裹。禁止识别到的 taskkill、Stop-Process、kill/pkill 等自由进程终止操作，返回明确失败及可用替代路径；不能只在 shell_exec_global 授权分类中检查。
- 模型需要取消任务时，由已有运行时持有的命令 Job/进程句柄执行；不让模型自行选任意 PID，更不按进程名称批量终止。若后续增加持久任务，使用运行时登记的 task_id 取消，不接受任意 PID。
- 如确实需要按 PID 操作，必须核对工具创建记录、进程句柄/启动时间与所属 Job，并禁止影响宿主、侧车、启动祖先及其他实例；PID 数字和 cwd 不能证明归属。
- 拦截产生审计事件，UI 工具卡片显示失败，模型得到“已拒绝进程终止，请等待构建锁/使用独立构建目录”的原因；不能拦截后静默返回成功。
- 规则覆盖显式误操作；字符串检查不能完整分析所有脚本、编码命令、Python ctypes 或本机程序。不得宣称完成安全沙箱，也不能认为只加几个关键词即可约束任意代码。

该阶段保留任意 shell 的日常开发能力，避免把全部 shell 改成结构化 argv 白名单；边界诚实标为误操作防护。提示词同步提醒，不把提示词作为唯一实现。

### 2. 消除构建锁诱因（输出目录隔离 implemented；正式入口建议保留）

- 启动宿主与 Agent 验证构建使用不同的 Cargo target/build 输出目录。Agent 目录由运行时按实例/代际计算绝对路径，例如 `<data_root>/builds/<generation_id>/cargo-target`，通过 CARGO_TARGET_DIR 注入工具执行环境，不能依赖 cwd。
- 如环境显式配置独立 build-dir，须同样避免共享；共享 registry 缓存仍可能有锁，需要等待并按超时返回可诊断结果，不能承诺隔离输出目录消除所有锁。
- 验证超时继续只清理本次 Job；锁等待不删除锁文件、不全局杀 cargo/rustc，不把启动用 cargo run 误认成挂死编译。
- 自我改进的正式运行入口优先复用预构建稳定宿主直接运行的 source runtime，候选在隔离工作树验证后再晋升。这样宿主生命周期不挂在 cargo run 下，但仍需要第 1/3 项，不能据此宣称进程不能被误杀。

代价：独立输出目录增加磁盘占用，首次编译可能更慢；可按实例/代际有界复用与回收，禁止清理当前使用中的目录。

### 3. 操作系统权限隔离（planned，需另行实现验收）

- 把通用代码/命令执行放到受限 worker，Windows 候选实现为 restricted token 配合对象 ACL；命令不继承管理员/调试能力或宿主的高权限进程/Job 句柄。
- 让受限执行上下文无法获取宿主/侧车/启动祖先的终止、写内存、复制高权限句柄、修改 ACL 等权限；仅隐藏 PID 或只检查 PROCESS_TERMINATE 不足以防止其他破坏路径。
- 稳定宿主/独立 broker 持有任务 Job 和真实管理句柄，验证所有权后取消任务。通用 shell、Python worker、npm/Cargo 脚本等任意代码入口须一致受限，不能留一个同权限旁路。
- 不可变监督实现及其加载路径、运行二进制、权限配置不能被进化任务写入或通过 sidecar 重载替换；可进化源码与候选产物在另外的可写区域。仅把 Python 检查模块命名为 supervisor 不产生不可变性。
- 实施前验证工具链读取、工作区写入、临时文件、网络与多实例行为；不能通过提升宿主为管理员来充当常规防护。正常用户关闭/重启应用仍由宿主控制。

这是加强版进程权限边界的设计方向，当前未实现，不能由私有 Job 或关键词检查的测试替代。

## 验收

1. 原始两条误杀命令及其显式 PowerShell 包裹在启动前拒绝，主应用/侧车存活且任务能继续；两个 shell 入口结果一致，拒绝审计和 UI 失败状态正确。
2. Cargo check/test 可使用独立绝对输出目录；宿主正在 cargo run 时不再争用同一输出目录；共享缓存锁超时可诊断。
3. 本次工具启动的后代仍能在超时/取消时清理，父宿主和其他实例不受影响；PID 复用/进程已退出不误杀新进程。
4. 第 3 阶段用独立一次性模拟宿主验证 taskkill、PowerShell、Python/Win32 的访问拒绝及运行时有权取消自身 worker；不向真实开发宿主重放全局杀进程命令。
5. 完整自我改进实机任务包含读、改、Cargo 验证、工具取消，宿主/侧车持续存活。字符串回归通过只完成第 1 阶段，不能置 OS 隔离验收为通过。

## 依据

- [Windows process access rights](https://learn.microsoft.com/en-us/windows/win32/procthread/process-security-and-access-rights)：进程访问检查、终止权限与句柄复制风险。
- [Windows restricted tokens](https://learn.microsoft.com/en-us/windows/win32/secauthz/restricted-tokens)：受限 token 的权限、SID 与访问检查机制。
- [Cargo build cache](https://doc.rust-lang.org/cargo/reference/build-cache.html)：target/build 目录和 CARGO_TARGET_DIR 配置。
