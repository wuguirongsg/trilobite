# 应用内自操作能力补齐评估

- 日期：2026-11-10
- 阶段：DESIGN
- 状态：proposed；仅源码核查与建议，未授权实施、未完成实机验收。

## 用户问题

希望智能体在 Trilobite 工作区打开 PPT 并放映、翻页，切换 Excel 工作表；进入 Agent 页面填写并发送提示词、选择模型与思考档位、添加附件；切换设置栏目、填写并保存设置。询问是否需要大量新工具以及复杂度。

## 当前证据

- `sidecar/tlb_agent/tools/app_control.py` 已有 get_app_state/get_app_config/open_view/open_workspace_file/open_settings_tab。
- `src-tauri/src/app_control.rs` 已有类型化动作、风险描述、幂等键、期限与回执；`ui/src/lib/appActions.ts` 已执行导航、打开文件、设置栏目与语音动作。
- `ui/src/components/workspace/DocumentPreview.tsx` 已嵌入 @file-viewer/react，处理文件字节、错误回退与复制；没有给 FileViewer 绑定 ref，也未发布页码/工作表/放映状态或控制动作。
- 本地安装的 @file-viewer/react 3.1.2 暴露 FileViewerHandle；core 声明 getViewState/applyViewState。具体格式对翻页、工作表与放映的支持仍需验证，不能由类型声明推出完整原生放映能力。
- `ui/src/stores/agentStore.ts` 已有按会话保存的草稿文字、附件及待发区。`ui/src/components/AgentPanel.tsx` 的 dispatchMessage/handleSend 与思考档位仍有组件内状态及编排；发送复用 startChatRun。
- 当前 UI 快照主要覆盖页面、文件、项目、未保存状态和设置栏目，尚未提供足够的文档/草稿/设置变更状态。

## 建议方向（未采纳实施）

沿用 Sidecar → Host 校验 → React action bridge → 已有 store/service → 结构化回执；按领域扩展有限工具，不为每个按钮建立工具，也不开放任意前端函数或 Tauri command。

1. 保留导航工具；补充可发现的能力和状态，按需加载详细动作说明。
2. 文档控制：查询就绪状态、页数/页码/工作表；跳转指定页、进入/退出放映、选择工作表。先验证预览库能力，再决定是否需要格式适配层。基本逐页展示与 Office/WPS 动画、音视频和完整放映兼容不是同一验收目标。
3. Agent 控制：明确会话，修改草稿、追加附件、选择会话模型/思考档位、提交消息；复用已有待发队列和运行服务。会话设置与全局默认分开，已开始的请求不追溯改变。当前运行向同一会话提交新消息时返回 queued 等状态，不能同步等待自身结束。
4. 设置控制：按已登记字段提供类型、可选值、保存/即时生效语义和影响范围；复用既有领域保存接口。支持先填草稿供用户看见，再显式保存；凭据不返回明文，监督/授权边界不开放任意修改。

公共要求：固定 project/conversation/document 身份，保护用户已有草稿；状态回读和实际执行回执；重试不重复发送或保存；切页、取消、重载与用户接管保持一致。

## 复杂度判断

这是已有基础上的中等规模增量，不是从零实现桌面自动化。打开页面/文件/设置已有基础；草稿与附件接入相对较小；模型/思考档位与发送为中等；文档基本控制为中等但取决于渲染器；全面设置覆盖较大，应按设置组逐步接入；完整 Office 放映兼容或外部 WPS/Excel 自动化单独评估。

建议先做一条真实闭环：打开 PPT → 等待就绪 → 展示指定页 → 确认状态 → 讲解 → 下一页；随后接工作表和 Agent 草稿/发送，再按组补设置。没有本机格式控制验证前不承诺精确工期。

## 本次范围

仅评估并记录，不更改运行代码、version.json、current-sprint 或 features passes，不重启应用或触发真实 Agent 任务。
