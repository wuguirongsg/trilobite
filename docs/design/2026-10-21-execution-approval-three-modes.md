# 执行审批三档：用户批准 / 帮我批准 / 完全访问

日期：2026-10-21。状态：**已实现（首版，部分未验证）**。

本文件取代 [2026-09-29 提案](2026-09-29-agent-approval-reviewer.md) 中「界面第一版不要加入全自动批准选项」的结论。改动理由见下，属于用户明确要求，不是实现时的自行扩权。

## 为什么加第三档

原提案只做「人工 / 帮我」两档，理由是：在当前同一 OS 用户权限下，任意脚本执行等于没有隔离，全自动批准会让「审批」变成装饰。用户要求按 Codex 式三档落地，并接受第三档等于无沙箱。

保留的分歧点：第三档确实不提供隔离，因此它被限定为「不再问人」，而不是「放开一切」。硬边界仍然先于档位判断，界面文案必须如实写「不是沙箱」。

## 三档语义

| 档位 | 判定者 | 会不会弹窗 | 拒绝或失败后 |
|---|---|---|---|
| `user` | 用户本人 | 弹窗等用户点允许 | 该次操作取消，如实回报 |
| `auto_review` | 独立审批审查器（无工具、独立上下文） | 不弹窗 | 给出理由，Agent 换安全路径或有界阻塞 |
| `full` | 无人判定 | 不弹窗 | 只有硬边界仍拒绝 |

## 权威来源与可信边界

- 存储：`_approval_modes.json`（Host 历史目录），键为会话 id；无记录即为 `user`。用独立文件而非 `_index.json`：老会话不必迁移，读档位也不牵动会话列表写路径。
- 写入口：Tauri 命令 `set_conv_approval_mode`，仅供真实用户界面调用。
- 读入口：`GET /conversations/:id/approval-mode`（Host API，只带 Bearer token），供 sidecar 回合开始时解析。
- 不接受：`ChatRequest` 里的任何模式字段、模型输出、网页/仓库文本、A/B 内部指令。

## 冻结语义

`_run_chat_stream` 在 run 开始时 `prepare_run_mode(req)` 解析一次，`bind_mode()` 绑到 ContextVar，`finally` 里 reset。运行中改档只影响下一轮，同一轮不会出现「前半段帮批、后半段直接执行」。

## 两处入口统一

`research_agent.py` 有两条审批路径：主工具循环的 `auth_calls` 分支，以及 `_invoke_tool_with_parent_policy` 嵌套调用。两者都先调 `approval.decide()`，只有 `ask_user` 才回落到原有 `auth_gate.request_auth`。只改一处会被换工具重试绕过。

## 硬边界（任何档位都先过）

确定性文本检查 `approval.hard_boundary_reason()`：

- 系统凭据存储（Keychain / `security find-*-password`）
- SSH 私钥与 `authorized_keys`
- 对 `generations/`、`self-guidance.md` 的写入

**这是启发式防线，不是沙箱**：能挡明显手法，挡不住等价改写。真正隔离仍是 planned 的受限 worker。

## 已知限制与未完成项

1. `approval_decision` 事件已由后端发出，前端尚未消费；运行中不显示「已自动批准 / 已自动拒绝」。
2. 伙伴自驱页（`InnerAbView`）启动区未加档位选择，当前只能从伙伴对话页工具栏设置。
3. 三档真实链路端到端未验证：本轮只有 Rust 编译、UI 构建、Python 导入与硬边界判定的冒烟。
4. `auto_review` 使用当前生效模型（`get_llm()`），与主对话同源，会犯错；审查失败一律拒绝（fail closed）。

## 审批触发规则（2026-10-21 追加，已实现）

审批不是「每次调用都过一遍」，而是按具体动作触发。人工档据此决定弹不弹窗，
帮我批准档据此决定要不要调审查器——两档共用同一张表，所以这张表的边界就是
被打扰频率与自动放行范围的唯一依据。实现见 `sidecar/tlb_agent/core/approval_rules.py`，
契约为 `sidecar/tests/test_approval_rules.py`。

| 工具 | 免审批 | 需审批 |
| --- | --- | --- |
| `shell_exec` | 只读命令；项目内常规读写（git add/commit、mkdir、跑测试） | 删除、提权、改权限、装依赖、`git push`、网络传输、写项目外路径 |
| `shell_exec_global` | 只读命令；可信根内脚本（沿用 `shell_policy`） | 可信根外脚本、含写意图的命令 |
| `python_repl` / `start_python_job` | 纯计算、读文件、项目内常规写 | `subprocess`/`os.system`、`eval`/`exec`、删除、网络请求、写项目外绝对路径 |
| `curl_fetch` | GET/HEAD 且无上传 | 写方法、携带数据或文件上传、`-o` 落地文件 |
| `wget_download` | — | 全部（文件落地） |
| `browser_act` | read / scroll / observe / navigate | click / type / eval |
| `playwright_interact` | 仅 get_content 类只读动作 | 点击、填写、执行脚本 |
| 截屏 / 摄像头 | — | 全部（隐私不可撤回） |
| 用户数据库写入 | 已授过权的表 | 未授权表 |

判定是三态：`True` 需审、`False` 免审、`None` 未覆盖（回落到原 `AUTH_REQUIRED_TOOLS`
名单）。未覆盖不等于放行，避免新增工具默认绕过审批。

每条命中都带可读理由（「检测到删除文件」「HTTP POST 请求」），显示在授权弹窗
与 `auth_required` / `approval_decision` 事件里，用户不需要猜为什么被拦。

**仍不是沙箱**：规则匹配可识别写法，等价改写（例如把命令写进脚本文件再执行）
仍可能绕过。这一层解决的是打扰频率与常见误操作，不替代受限执行环境。



## 后果导向审查（2026-12 调整，已实现）

用户反馈：帮我批准档过严——`approval_reviewer` 的判据第一条是「是否与用户本条消息
明确要做的事直接相关」，长任务里用户回一句「继续」之后，后续每一步都被判超范围；
且拿不准 / 模型失败一律 deny，Agent 只能换路重试，效率很低。改为：

- **判据换序（后果优先）**：默认放行只影响本机或当前工作区、可回退的操作；用户交代
  的是整件事，过程中的合理手段（建工程、装依赖、写文件、跑脚本）不再因「原话没提」
  被拒。只有不可逆外部副作用 / 离开工作区 / 系统级改动 / 提权 / 采集隐私才不直接
  放行。输出三态 `allow` / `ask_user` / `deny`，拿不准转 `ask_user`，明确有害才 `deny`。
- **意图范围放宽**：`approval.build_intent_text()` 取最近 6 条用户消息（每条 400 字、
  总 1500 字）作为审查意图；主循环在 run 开始时 `bind_intent()`，嵌套工具调用与主循环
  都从同一份上下文取，不再只传最后一条 user 消息。
- **同签名放行缓存**：同一 session、同工具、同参数（canonical JSON）的 allow 结论
  缓存 30 分钟（上限 512 条），`source=reviewer_cached`，不再重复请求模型；
  session_id 为空或 ask_user/deny 不进缓存。
- **失败回落本地规则**：审查器超时 / 模型异常 / 输出不可解析 → `approval_rules.severe_action()`
  判定：高危转 `ask_user`，非高危 `allow`（`source=reviewer_fallback`），不再一律拒绝。
  该表比 `_SHELL_CRITICAL` 窄：`npm i -g`、npx 缓存、项目内装包不算高危；
  sudo / 删除 / 改权限 / 系统服务 / dd / brew-apt / git push-等远端操作 / 网络传输 /
  写项目外 / 截屏摄像头 / 非只读网页动作才算。
- **硬边界不变**：`approval.hard_boundary_reason()` 仍先于档位判断（凭据、SSH、
  监督层写入照旧拒绝）。
- UI「帮我批准」描述文案同步改为「默认放行可回退的操作，不可逆或系统级改动才拦你确认」。
