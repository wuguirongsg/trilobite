# 语音机器人项目切换与执行范围

日期：2026-11-09
阶段：DESIGN → BUILD（用户确认“那你接入一下吧”）
状态：experimental；语音专用入口已接线，自动化及构建证据见 `docs/testing/2026-11-09-voice-project-selection.md`；真实模型/原生语音验收未执行。

## 用户反馈

用户希望语音机器人能够方便地切换项目、阅读不同项目代码，并认为在任务要求内直接写项目文件也可以。当前文件工具依赖项目，但语音工具没有项目选择入口；不能仅以“破坏边界”为由禁止该能力。

## 实施前源码核对

- 语音仍使用自身 ReAct；整轮调用次数、轮数与总时长上限已经取消，并非已恢复完整主 Agent 工具或机器人自有后台执行。
- `voice/read_tools.py:201` 已注册 `list_projects`、`list_dir`、`read_file`、`shell_exec`、`shell_exec_global`、`python_repl`，没有 `switch_project`。
- `resolve_scope()` 从 Host 应用快照取得当前项目和工作区，再附加已生效可信根；`file_scope()` 在实际调用时重新核对。文件工具不能单靠传另一个项目的绝对路径扩大范围。
- Shell、Python 已具备写文件能力；`voice/react.py:_authorize` 接主 Agent 共用的审批规则与 full / auto_review / user 档位。Python 不是文件系统沙箱；Shell 的 cwd 也不构成进程文件访问隔离。
- `shell_exec_global` 支持绝对 cwd，但当前实现仍先调用 `file_scope()`，无有效应用项目时会先失败。它不更新 `read_file` 等工具的项目范围，也不能替代一致的项目选择入口。
- 现有 `switch_project` 只注册给全局 B 的有效执行轮次；`prepare_b_project_switch()` 经 Host 签发范围，主 ReAct 的 `_activate_b_project_selection()` 才安装工作区、加载规则并重建后续工具。语音不能仅导入同名工具，也不能冒充 B 身份使用其范围。

## 采纳方案与实施

新增Host令牌保护的`GET /voice/projects/:project_id/scope`，直接核验未删除的已登记项目并返回规范化本地目录与标题；不借用B身份，不写项目绑定表。语音会话归属及轮次由既有VoiceToolTasks核验，Host不另建语音会话状态表。选择只保存在现有QuerySession，关闭/重建语音会话后不恢复。文件读取/项目检索及Shell采用该选择；项目目录变化要求重新选择，普通可信根增删仍按现有范围版本失效处理。

切换时加载既有项目规则解析器的结果，更新当前模型系统上下文；后续轮次携带该语音会话的项目上下文，旧项目规则不再作为当前系统规则。切换与其他工具同批时整批返回可纠正错误，模型需单独重发切换。文件回执增加project_id，切换取消旧范围只读查询并清除其缓存；全局历史/时间查询和既有B委托不变。Shell审批前固定工作区，审批参数附实际cwd，真正执行时复核同一范围。Python保留原进程语义，不改变全局cwd，提示词要求明确绝对路径。

支持语音侧 `switch_project(project_id)`。项目切换是明确工作对象，是否执行写入由用户任务与既有权限决定；不因切换项目额外强制委托 B。

实施路径：

1. 用现有 `list_projects` 识别已登记项目，名称有歧义时澄清；Host 验证真实 project ID 与可用目录，语音适配器核验当前会话/轮次，不接受模型自行声明可信根。
2. 为语音会话维护独立当前项目。未显式选择时可继续兼容当前应用项目；选定后以语音选择为准，不因用户浏览其他项目而偷偷换根。切换不修改主界面项目或 B/A 的绑定。
3. 切换成功后同步更新文件工具、项目检索、项目 Shell cwd 及相关项目上下文；先加载目标项目规则再执行后续操作。切换调用独立结算，不与依赖新范围的操作并行。
4. 每次实际操作固定项目 ID、规范化根和范围版本。切换不把旧项目在途操作、审批或回执解释成新项目的操作；旧证据保留来源，项目根变更需重新核验。
5. 用户任务内的读写沿用现有审批档位，不为所有常规写入另设逐文件确认。切换本身不扩大用户任务，也不绕过宿主、监督器、凭据或外部不可逆动作的已有边界。

可选方案是给每个文件工具增加 project_id；该方式适合显式并行读取，但本次用户目标是连续切换项目工作，统一选择入口更符合现有工具用法。Host 既有跨项目只读端点可作实现参考，语音身份能否直接使用仍需核对，不能把 B 专用端点当作语音现成权限。

## 验收目标（自动化已实施，真实模型/原生仍planned）

- 连续切到项目 A、读文件，再切项目 B、读同名文件；返回来源、文件内容及 Shell cwd 均对应实际选择。
- 用户浏览其他 UI 项目时语音选择保持；未选、项目无目录、项目删除或目录变更时结果明确。
- 切换前后的在途文件查询、写入审批、回执不混用；错误项目 ID 或失败切换不污染原范围。
- 加载项目规则；按既有档位验证任务内写入、拒绝与取消，不伪装成 B/A。
- 自动化之后仍需真实模型 / 原生语音验证；版本0.4.65→0.4.66，Sprint记录授权，新增feat-voice-project-selection保持passes=false。

源码依据：`sidecar/tlb_agent/voice/read_tools.py`、`sidecar/tlb_agent/voice/react.py`、`sidecar/tlb_agent/core/companion_project_selection.py`、`sidecar/tlb_agent/tools/project_tools.py`、`sidecar/tlb_agent/agents/research_agent.py`。历史交付记录：`docs/testing/2026-11-08-voice-exec-toolchain.md`。
