# 工作中新增约束

- [2026-10-13] CEF 多 BrowserView 工作区关闭不能只询问左侧主网页，亦不能在窗口/Browser销毁两条件未同时满足时调用 quit_message_loop；否则可触发 teardown watchdog。三个视图协调 try_close_browser，最后视图关闭后下一UI task关闭Window，确认Window销毁且Browser集合为空再退出。当前三视图版本实机exit 0，保留生命周期日志。— `docs/testing/2026-10-13-browser-css-toolbar.md`。

- [2026-10-12] CEF 图标的 2× PNG 必须同时缩放画布与实际图形：只把画布从 18px 扩到 36px、SF Symbol 仍按 14pt 绘制，会让 Retina 下图形缩到约一半。已修复现有生成脚本为 18pt × scale、22px × scale，复用同一套 assets/icons；macOS 实机显示和导航已验。

- [2026-10-12] CEF 独立宿主已取得 macOS 可见页面与手动交互证据，但 wrapper 默认原生窗口回调返回 0，需显式按钮/resize 与 macOS 原生 Edit menu 才能获得完整手动操作。中文粘贴不证明 IME，helper seatbelt 参数不证明有效沙箱；可信 UI 分离与 Windows 最小启动仍未实施/验证。默认 Chromium 后台服务/组件下载存在，无 Agent 不等于离线，接入前须审查隐私及安全更新策略，不禁用 sandbox/安全更新作为捷径。— 见 `docs/testing/2026-10-12-cef-c0-feasibility.md`，C0 feature 保持 false。

- [2026-10-10] 真实原生网页的人工输入可绕过 Agent 队列，接管必须验证宿主/原生输入屏障，不能只靠 React 遮罩或取消 LLM。当前锁定 Tauri 2.10.3 子视图 API 受 unstable feature 约束，没有 latest 的 eval_with_callback；WK data_store_identifier 要求 macOS 14+。不同平台需专属自动化与 profile 适配，不能直接沿用 Chromium Playwright。— 依据锁定上游源码，见 `registry/decisions/2026-10-10-visible-shared-browser.md`；尚未原型验证，不自动提高最低系统版本。

- [2026-10-10] 协作浏览器设计不能把 ChatRun 的事件重连当执行恢复：当前 Supervisor 重启把活动 run 标 interrupted，start 按 turn 去重，ReAct 非授权工具可并行；auth_gate 仅 120 秒内存等待。持久人工接管需 runs.db 同库 checkpoint/HumanTask、明确 suspend/resume 与浏览器资源串行屏障。原生视图需宿主生命周期管理；采用独立浏览器子进程时，才需扩展当前仅登记 sidecar/local_ai 的 RuntimeInstanceManager children/receipt。— 源码核对，详见 `docs/design/2026-10-10-shared-browser-implementation-plan.md`，尚未实施。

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
