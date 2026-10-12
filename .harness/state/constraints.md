# 工作中新增约束

- [2026-10-12] **在受限 agent 会话（DSH/Codex）的 workspace 内构建，产物会继承该 workspace 的可继承 Low 完整性标签**；Windows 启动带 Low 标签的 EXE 会把进程降为 Low，于是它写不了正常用户对象（数据根 `~/.trilobite-dev`），表现为 SQLite `attempt to write a readonly database`，其派生进程写工作区外路径则是 ACL 层的 PermissionError。**判别特征：「改动前好、重新编译后坏」**——旧产物早于标签存在或来自工作区外，新产物落在标签树内。**不是代码缺陷，也不是 DACL 缺陷**：目录/文件 ACL 与 DOS 属性全部正常、启动终端为 High 且自身可写数据根，只有进程完整性级别降了。规避：把构建输出放到 workspace 之外（`CARGO_TARGET_DIR`，与自身源码构建已有的隔离思路一致）；或给产物重新标 Medium（代价是受限子进程此后写不进该目录，且每次构建都要重做）。DSH 自身文档把这一条列为已知限制，内置 `diagnose-windows-sandbox-acl` skill 明确写「无法修复影响工作区外程序的 Low 标签可执行文件」。— 用户 2026-10-12 探针（父终端 High、子进程 Low）+ `icacls`/`attrib` 全正常 + DSH 沙箱文档。

- [2026-10-12] **能力层有实现 ≠ sidecar 能调到**：`/workspace/write-scoped` 在 Python 侧有客户端与路由（`host_client.write_workspace_file_scoped`、`files.py:_write_scoped` 第 3 条），Rust 侧也有完整实现——但只以 Tauri 命令 `write_workspace_file_scoped` 暴露，**没挂 HTTP 路由**；而 sidecar 只走 Host HTTP，于是"往可写可信根写文件"必然 404（`_post` 对 >=400 直接抛 RuntimeError，无回退）。`write_text_in_roots` / `resolve_in_roots` 此前整仓零测试，所以一直没被发现。已补 HTTP 路由（复用 `write_text_in_roots`，不新造授权逻辑）与三条契约测试。**遗留**：Host 仍信任调用方传入的可信根列表（与该 Tauri 命令一致）；更严格的形态是 Host 自己读 `trusted-roots.json` 判定，属独立课题。— 用户 2026-10-12 实机截图（HTTP 404）+ 源码核对 `src-tauri/src/host_api.rs`、`src-tauri/src/commands/workspace_fs.rs`、`crates/trilobite-capability/src/workspace.rs`。

- [2026-10-12] 未绑定项目的对话曾经**没有任何命令行工具**：`_UNBOUND_WORKSPACE_TOOL_NAMES` 把 `shell_exec` 与 `shell_exec_global` 和"隐式以项目工作区为根"的工具一起摘掉，模型只能退到 `python_repl`。而 `python_repl` 既不在该裁剪名单、也不在 `AUTH_REQUIRED_TOOLS`，且 `build_python_builtins` 的 `__import__` 未做白名单，于是能无视可信根读写任意路径——**「授权目录」边界被绕过，且执行被从有策略/有审计的通道挤到了没有的那条**。已把两个 shell 工具移出裁剪名单（它们的 cwd 不隐式依赖项目绑定），并让 `unbound_scratch_root()` 委托 `paths.scratch_dir()`，保证未绑定对话的 shell cwd 真实存在。仍待决策：`python_repl` 的隔离边界不是沙箱（进程内 exec 可逃逸），文档已不再声称隔离；要真正强制"非授权目录需手动授权"，须独立设计受限 worker 或与 `run_shell` 同级的托管子进程，**不能靠 `__import__` 白名单冒充**。— 用户 2026-10-12 实机截图（未绑定对话，Agent 用 python_repl 读 C:\ 并自述 shell 工具未绑定）+ `sidecar/tlb_agent/tools/project_tools.py`、`sandbox_common.py`、`advanced.py`。

- [2026-10-08] `features.json` 的 `_readme` 规定只允许把 `passes` 由 false 改为 true、**禁止删除条目或改 description**；因此已退役的功能无法在 features.json 中表达。世界观察 + OrganismCore 共 36 条相关条目仍为 `passes=true`，与代码现实不一致。若要消除该不一致，需用户先放宽该协议约束；在此之前，ADR（`registry/decisions/2026-10-08-retire-autonomy-and-organism.md`）、`current-sprint.md`、README 与本文件是退役事实的权威记录。

- [2026-10-06] A2UI 里两类写法会**静默失效**，改组件样式前必须先确认产物：(1) `preflight: false` 且 App.css 只为表单控件补了 `border-style`，于是 Tailwind 的 `border-*` / `divide-*` 在 div/section/table/th/td/button 上**整条不渲染**（实测合成 `div.border.border-outline-variant` 计算值 `border-style: none`、渲染厚度 0）；(2) 颜色用 `var(--ink-*)` 时 Tailwind 无法套 alpha，含 `/NN` 的类（`bg-primary/90`、`ring-primary/30`、`border-outline-variant/50`、`divide-outline-variant/50`、`hover:bg-on-surface/5` …）**整个不生成 CSS**，等于没写。修描边要在 A2UI 作用域用 `:where()` 补 `border-width: 0; border-style: solid`（两条必须同时写，只写 style 会激活 `border-width: medium` 的 3px 初始值），且特异性必须为 0，否则会压过 Tailwind 工具类。— R3-3/R3-4 实测，见 `docs/testing/2026-10-06-a2ui-r3-3-4-form-and-choice.md`。

- [2026-09-30] 新伙伴 B 收件箱不能把 `/chat` 请求体里的 `role`、`origin` 或客户端自填 `sender` 当成可信消息来源：现有前端直接 POST 完整历史到 sidecar，`server.py` 对 sidecar API 使用 `allow_origins=["*"]`；当前 `ChatRunSupervisor` 还以 `session_id` 同时作为会话作用域和单活动运行槽。需由可信 Host 入口签发用户身份，并分离执行 lane 与 Host 项目绑定作用域，才能实现 A 工作时用户插话。— 源码核对 `ui/src/components/agent/chatRunClient.ts`、`sidecar/tlb_agent/server.py`、`sidecar/tlb_agent/core/chat_run_supervisor.py` 与 `chat_admission.py`。

- [2026-09-30] “帮我审批”会话模式即使存于 Host 权威索引，若任意脚本与 Host 同 OS 用户权限执行，仍可能直接改持久状态或访问 Host API；可信会话字段不能替代进程/文件权限隔离。任意 shell/Python/安装脚本/构建测试的自动批准须等待受限 worker 与稳定 Host/broker 边界验收；短期预览只开放有真实执行约束的操作。— 见 `docs/design/2026-09-30-agent-approval-reviewer-plan.md`。

- [2026-09-29] 用户明确共享 Hook 不可随 Windows 适配改写：`.harness/hooks/`、`.codex/hooks.json` 与 `.claude/settings.json` 保持原样，W13 本轮撤回并延期。其他系统拉取必须保持兼容；后续平台入口方案须另行论证并验证 macOS。

- [2026-09-29] Windows 开发自我改进不得用全局 `taskkill /F /IM cargo.exe /T` 清构建锁：cargo run 的后代包含当前宿主，该命令会杀死自身智能体。已补共享 shell 显式误操作拦截与自身源码 Cargo 输出隔离，原生 178 项通过；私有 Job 仍只管回收，任意脚本/可进化代码的 OS 权限边界待实现，需重启 sidecar 生效。— 见 `docs/testing/2026-09-29-self-host-process-protection.md` 与原退出诊断。

- [2026-09-29] 审计后的四项 Windows P0 已实施：按命令 Job/启动门、逐段授权、worker UTF-8、CRLF/BOM 编辑，原生组合回归 303 passed、1 deselected。外部 shell 任意编码不能保证自动识别；UTF-8/常见 UTF-16/Windows ANSI 为当前支持范围。真实 Tauri/macOS/设备/分发仍待验；下面两条为改造前审计历史，不应再视为未修复 P0。— 见 `docs/testing/2026-09-29-windows-tools-adaptation.md`。

- [2026-09-29] Codex Windows 沙箱可能在 pytest 创建临时目录后触发 ACL 拒绝，asyncio 子进程也可能 WinError 5；相关原生隔离测试可通过。不能把这些宿主沙箱限制当作产品缺陷。运行本仓 native pytest 使用新的 workspace 临时目录且禁用 cache/bytecode；不删除或重用未验证目录。— 本次回归证据。

- [2026-09-29] Windows 工具审计已复现：shell_exec 的进程组清理使用仅 Unix 可用的 os.getpgid/os.killpg；原生 Windows 普通 echo 可执行，不能误报为所有命令均无法启动。文件编辑对 CRLF/LF 精确匹配失败，路径字符串前缀对大小写敏感，搜索文本扩展缺少 ps1/bat/cmd/psm1/psd1。— 当前源码与本机无副作用探针；待适配，未改功能状态。

- [2026-09-29] Windows cp936 环境下，shell_exec 固定 UTF-8 解码会损坏 GBK 输出，shell_exec_global 的默认 text=True 解码可丢失 UTF-8 输出；异步 worker 的 UTF-8 JSON 输入与默认系统 stdin 编码不一致，中文 Python 任务可失败。shell 全局只读判定还会错误放行 echo 后接 & del/Remove-Item 的复合字符串；只运行了分类函数，没有执行删除。— 当前源码与本机探针，需统一内部 UTF-8 协议和按真实 shell 保守判定授权。

- [2026-09-29] 用户将目标明确为接话/承接与语气词的口语稿，而不仅是音调变化。11:42 新 sidecar 任务两条旁白仍为书面流程说明，没有语气标签或“收到/好的/我看看/咦/哦/哈哈”；语音服务直接合成原文，筛选器不删除这些词。建议隔离口语表达责任，尚未实施；真实声音能力仍须独立音频验证。 — 运行 `f5c61936-0621-4038-b8fa-bf5399349d00` 的公开事件、11:35:55 sidecar 启动时间和源码目录证据。

- [2026-09-29] 真实 DeepSeek 任务 `0aa4ad64-d86d-4ea3-9f24-b9bbf293cb04` 的三条旁白均降级自然，公开 content 没有任何语气标签；11:08 启动的 sidecar 已使用本仓源码，不能归因于旧服务。上一版可选提示/参数测试未验证真实模型遵循。需加强输出约定并用同文本独立试听分开验证文本和声音，不能把更多“惊喜”参数测试当作听感通过。 — 只读运行账本/进程目录证据。

- [2026-09-29] 改造前豆包 TTS 固定使用“自然、平静”，本次已改为五种白名单语气的动态 context_texts；2.0 指令仍须匹配支持的音色，不能直接套其他版本的 emotion/emotion_scale。文本口语化和动态语气效果需分别实测，字幕截图不能证明音频自然度。来源：`sidecar/tlb_agent/voice/providers.py` 和 `docs/design/2026-09-29-expressive-agent-commentary.md`；参数回归通过，尚未执行真实音频 A/B。
