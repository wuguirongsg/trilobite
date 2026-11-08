# 语音智能体执行工具链（REQ-204 ~ REQ-208）

日期：2026-11-08
范围：伙伴机器人（语音 ReAct）的授权通道 + 五类执行工具

## 做了什么

语音侧工具从 32 项扩到 40 项，新增：

| 工具 | 执行位置 | 审批 |
| --- | --- | --- |
| `read_image` | sidecar 主进程（需 Vision 凭据） | 不在审批表内，靠路径限制 |
| `shell_exec` / `shell_exec_global` | sidecar 主进程 | 按 `approval_rules` 关键动作判定 |
| `python_repl` | sidecar 主进程 | 按 `approval_rules` 判定 |
| `capture_screen` / `inspect_screen` / `capture_camera` / `inspect_camera` | sidecar 主进程 | 一律需审批（隐私不可撤回） |

## 授权链路

语音侧与主 Agent 走**同一套三档**，不是另立一套：

```
approval_rules.assess(工具, 参数)        # 这次调用要不要审
  → approval.prepare_run_mode(req)      # 会话档位（Host 只读，每 run 一次）
  → approval.decide()                   # 按档位分流
      full        → allow（直接执行）
      auto_review → approval_reviewer 独立审查器逐项判断
      user        → ask_user
  → ask_user 时：主 Agent 走聊天 SSE 授权窗，语音走 auth_bridge 点按
```

关键事实：

- Host 侧默认档位是 `AutoReview`（`conv_history.rs:307` 的 `unwrap_or`），回落顺序为「会话设置 → 新会话默认 → 最保守值」。
- 语音会话的 session_id 不是已有 conversation，因此会回落到新会话默认，**默认也是代审**。
- `auto_review` 由 `approval_reviewer.review_request` 判定：独立上下文、无工具、fail closed（超时/不可用/解析失败一律拒绝），不是主对话模型自授权。
- `assess` 返回 `None` 时，语音侧查 `_VOICE_AUTH_REQUIRED` 显式名单（等价主 Agent 的 `AUTH_REQUIRED_TOOLS`），名单内才拦。

## 边界与已知取舍

1. **语音侧 shell 超时上限 180 秒**（默认 60）。能跑单测，跑不了完整构建。长任务提示词明确交 B，不新建异步 job 机制。
2. **`python_repl` 不是沙箱**，权限与 sidecar 进程相同。审批是唯一门槛，提示词已明示。
3. **`capture_screen(target="desktop")` 不会终止语音会话**。核实 `lib.rs:736/821`：`voice-window-hidden` 只在 Companion 窗口 `CloseRequested` 与 `hide_companion_control_window` 时触发，而截图隐藏的是 main 窗口。真实影响是机器人自身窗口仍在屏幕上、可能被截进画面，已在工具描述与提示词里写明。
4. **`shell_exec` 无当前项目时不执行**。cwd 由 Host 快照决定，不接受模型指定；`shell_exec_global` 接受绝对 cwd 但需过审批。
5. **`read_image` 越界直接拒绝**（`path_outside_scope`），不做"先读再判断"。允许范围：当前项目、已生效可信根、数据根 capture 目录。
6. **不实现 `switch_project`**。`resolve_scope()` 每轮从 Host 快照重建，模型写不进去；跨项目只读应走 Host 现成的 `/companion/projects/:id/files`，另案处理。
7. **授权卡片需要点按**，与 hands-free 语音体验有冲突。这是有意的：不可撤回操作上不接受口头确认。

## 验证范围

已验证：

- 后端语音全量 `371 passed`（含新增 22 项：授权桥 7、read_image 4、shell 5、python 8、capture 5）
- 前端 `tsc --noEmit` 通过；语音与 companion 测试通过
- 授权桥覆盖允许/拒绝/超时/会话取消四条路径
- 审批分流覆盖 user（点按允许/拒绝）、auto_review（allow/deny）、full、以及"不在审批表内不打扰"共五条

未验证：

- 真实设备上的屏幕录制与摄像头权限弹窗行为
- 真实模型下 `auto_review` 审查器的判定质量（测试里是 mock 的）
- 语音端到端：用户说话 → 工具执行 → 语音播报结果的完整链路
- 完整后端测试集（只跑了 voice 子集与前端）
