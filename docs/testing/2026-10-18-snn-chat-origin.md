# SNN 对话工具来源标记

状态：implemented（来源透传、显示与保存）；SNN 行动能力仍为 experimental。后续真实场景由用户测试。

## 本次实现

- 仅接受执行器 SSE 事件顶层 `source: "snn"`；不根据工具名、参数或模型文本猜测来源。
- 单次工具卡片显示带 CPU 图标的“SNN 自主发起”，运行中、成功、失败均保留；来源不代表执行成功。
- 连续调用折叠组显示“SNN 自主发起 N 次”；展开后可查看具体每次调用。普通调用不会带该标记。
- 来源随 blocks/toolCalls 写入现有会话存储，并纳入保存指纹。切换会话及重启后从新保存的历史恢复。
- 旧历史若缺少来源字段则保持无标记，不反推来源。已存在事件中的顶层来源在 SSE 重放时按同一路径恢复。

## 验证

- 定向：ToolCallBlock / chatRunClient / convStorage / streamBlocks / MessageBubble 共 100 项通过。
- 前端全量：63 个文件、516 项通过。
- TypeScript 无错误；生产构建通过（保留既有 Browserslist、chunk size、动态导入提示）。
- impeccable detect 本次目标文件结果 `[]`。
- 使用真实 ToolCallBlock/ToolCallGroup 与 App.css 的临时本地夹具，核对 1280px 与 360px、浅色与深色、运行/完成/失败、普通调用与混合折叠组；标签可见且无挤压。临时页面已删除。
- 截图是组件夹具，未声称本次执行真实 SNN 任务或验证持续学习。未调用外部模型。
- 按原 `pnpm tauri dev --no-watch --config src-tauri/tauri.no-watch.conf.json` 重启开发版，避免无文件监听服务器继续提供缓存旧组件。

![卡片来源标记](assets/snn-origin/card-preview.png)

完整截图：[浅色宽屏](assets/snn-origin/light-wide.png)、[深色宽屏](assets/snn-origin/dark-wide.png)、[浅色窄屏](assets/snn-origin/light-narrow.png)、[深色窄屏](assets/snn-origin/dark-narrow.png)。

## 用户接手

在重启后的开发版发起项目分析任务，检查实际由 SNN 发起的文件读取/搜索是否带标记，观察是否选择合理文件、及时停止。SNN 决策停止或让给大模型时，不会生成虚假的工具标记。本次不扩展接话、联网动作或持续学习能力。

## 运行时学习与持久化核对（接入持续学习前的历史结论）

后续实现与当前状态见 [持续学习验收记录](2026-10-18-snn-continuous-learning.md)。以下保留当时核查结果，不再表示最新运行能力。

- 已训练权重保存在 `.build/snn-prefetch/policy.json`，源码模式 runtime.json 指向绝对路径；每轮 prefetch 启动 act 子进程并从该文件加载。只要文件与配置保留且校验通过，应用重启继续使用既有模型。任务短期神经状态会清空，不等于清空权重。
- 当前模型清单记载 52 条独立夹具轨迹、8 轮训练，教师为 fixture instructions，不是日常聊天或真实大模型教师。
- 当前 act 只调用 load/reset_task/choose，没有 learn/save；sidecar prefetch 明确不训练或晋升模型。工具结果进入当前任务 observation，改变下一步选择，但不更新长期权重。聊天账本持久化也不等于训练。
- 独立 Rust train 工具已有增量 learn、旧样本 replay、generation/parent 与 save 能力，但尚未接入真实聊天的样本收集、反馈标注、训练调度、候选评测及晋升链。不能把现状称为运行中持续学习。
- 本次为代码/本地配置只读核查，未启动训练、未修改模型、未运行新任务或新增实测。
