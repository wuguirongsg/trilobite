# 应用内自操作设计源码复审

- 日期：2026-11-13
- 阶段：VERIFY / DESIGN
- 范围：核对用户提出的 3 项 P0、9 项实施约束及 3 项文档更正，修订[设计](../design/2026-11-13-app-self-operation.md)。
- 证据：当前仓库源码、本地 `@file-viewer/*` 3.1.2 导出与 `.d.ts`。**未做运行时、真实文件、模型或新旧组件组合实测。**
- 结论：大部分值得采纳；P0-3 的修法、P1-7 的现状描述及“subscribe 仅存在于 Provider”需要更正。应用能力设计仍为 proposed。

## 逐项结论

| 编号 | 核对结论 | 采纳方式 |
|---|---|---|
| P0-1 | 主体成立：通用 ViewState/PresentationOptions 不是具名放映或工作表控制协议；不能仅凭 extra 可容纳任意键认定实现支持 | S1/S2 标 planned/依赖接口扩展阻塞；S0 包含 generation/buffer/挂载/ready 生命周期与公开控制接口扩展决策，不只加 ref。暂不批准私有 extra/DOM 路线 |
| P0-2 | 成立：主 Agent 结果没有 actionId；新调用重新 uuid4；POST 异常不查询。语音已有固定身份与 unknown 回执范式 | 主通道按 run/toolCall/子序号固定身份，在原 Chat Run 事件中持久化 intent 后 POST；新工具始终回 JSON+句柄，异常查同 ID，不建第二套账本 |
| P0-3 | 兼容问题成立；全字段并集不是充分或最稳妥的修法 | 三端按版本严格判别结构，Host/UI 版本协商与分发门禁，旧 UI 默认 v1；解析错误隔离并可诊断，不能吞错后停 accepted。executionKnown 是工具 envelope 字段，不加到 v1 receipt 顶层 |
| P1-4 | 成立：现自动预加载从 match_pack_ids 取匹配包，放入目录不自动获得排除属性 | 元数据 auto_preload=false，在预加载选限额前硬过滤，保留搜索可发现性并回归其他包 |
| P1-5 | 成立：light 仅取 logic 且再筛名称；tiny 不读取包；loader 当前不先核对可装配性 | 应用包首批 full-only，loader 在修改 loaded_ids 前拒绝其他档位；实际绑定与成功响应一致 |
| P1-6 | 成立：catalog 测试明确依赖 app_control 分组、always_on 和 badge | S0 显式迁移断言，验证目录投影、真实工具绑定、按需加载与兼容导出，不跳过测试 |
| P1-7 | 部分成立：恢复队列串行 await；实时事件以 void handleAction 启动，可能并发。不是整个 bridge 全局串行 | 两入口合流至领取/资源调度；同资源和依赖有序，独立查询/草稿不被语音长等待阻塞 |
| P1-8 | 成立：当前 UI/file store 每次订阅回调都上报；直接扩到草稿会放大请求量 | 合并脏域、有界频率、单请求在途、epoch+序号防陈旧；人工编辑版本本地立即生效，回执不依赖节流缓存 |
| P1-9 | 成立：若 v2 同时保留顶层和 target 项目会有双真源 | v1 顶层 projectId 保留；v2 只认 target.projectId，拒绝重复顶层字段，解码为同一内部规范值 |
| P1-10 | 成立：当前仅 CREATE TABLE IF NOT EXISTS，没有新增领取列迁移 | 明列事务迁移、重复升级、legacy/null 行兼容及旧 accepted 不默认重放；保留原账本 |
| P1-11 | 成立：descriptor 与 action_names 是两处独立维护 | 统一动作描述注册，supportedActions 从中按协议/消费者能力投影，契约校验可见与可执行一致 |
| P1-12 | 成立：无应用 schema 不等于无目录/历史开销；当前目录展开每包工具摘要 | 应用目录只保留每包一行摘要，明细 search/load；默认目录/schema/说明/历史分别测量，不虚报零 token |
| 文档更正 1 | “subscribe 只存在于 FileViewerViewStateProvider”不成立于当前安装版本 | 精确标明 React handle 继承链、handle.subscribe 的 ViewerStateListener 与 Provider.subscribe 的 viewState-change 两种签名；不删除真实存在的方法 |
| 文档更正 2 | 值得采纳；当前按名去重取首个，不会自动验证不同实例的语义一致性 | app_inspect 单例，不捕获请求身份到共享可变对象；同名 schema/描述指纹不一致则拒绝装配 |
| 文档更正 3 | 成立：已有 activate 参数分支，缺口是返回契约与部分成功事实 | S5 改共享服务返回结构，UI 消费为原反馈；S6 才开放安全激活/重启，不仅“拆函数” |

## 关键证据位置

路径均相对仓库根；以下行号对应本次读取，后续可能漂移。

- `ui/node_modules/@file-viewer/react/dist/index.d.ts:4`：`FileViewerHandle extends ViewerControllerHandle`，FileViewer forwardRef。
- `ui/node_modules/@file-viewer/core/dist/browser/controller.d.ts:27`：ViewerState 包含 loading/ready/error 和可选 viewState；`:105` 起的 handle 声明包含 getController/getViewState/applyViewState，`:134` 明确有 `subscribe(listener: ViewerStateListener)`。
- `ui/node_modules/@file-viewer/core/dist/contracts/types.d.ts:249`：PresentationOptions 为渲染设置；`:1122` 为通用 ViewState；`:1146` 为另一个可选 FileViewerViewStateProvider。
- `ui/node_modules/@file-viewer/renderer-presentation/dist/index.d.ts`、`renderer-pptx/dist/index.d.ts`、`renderer-spreadsheet/dist/index.d.ts`：导出 renderer/handler，无具名工作表或放映控制器。JS 内有放映按钮和 sheet 内部状态，但这不构成公开命令契约。
- `ui/src/components/workspace/DocumentPreview.tsx:43`：整文件 buffer 加载；`:172` 只按 relativePath 设 key；`:178` 仅消费 state.error。
- `sidecar/tlb_agent/tools/app_control.py:28`：uuid4 身份；`:47`：文本格式不返回 actionId；`:57`：POST 异常无恢复查询。
- `sidecar/tlb_agent/voice/app_tools.py:44`：uuid5 身份；`:54` / `:86`：查询和异常路径带 unknown/禁止盲重发结果。
- `src-tauri/src/app_control.rs:60` / `:746`：严格字段与单版本；`:316`：现表；`:350`：pending 读取；`:809` / `:823`：两份动作目录。
- `ui/src/lib/appControl.ts:115`：unknown-key 检查；当前 TS parse 函数不做完整值验证，新增版本时需补真正的判别校验，不能只改类型声明。
- `ui/src/lib/appActions.ts`：`handleAction` 内 await；`listPendingAppActions` 循环逐项 await、尾部 catch 吞错；实时事件 `void handleAction(...)`；store 变更直接 report。
- `sidecar/tlb_agent/tools/tool_packs.py`：`tools_for_packs` 按名取首个；`build_pack_catalog` 每包输出描述与工具摘要；`match_pack_ids` 参与自动匹配。
- `sidecar/tlb_agent/agents/research_agent.py`：`load_tool_pack` 未先验证 tier/真实装配；`_build_light_tools` / `_build_tiny_tools` 过滤；`_preloaded_pack_ids_for_tier` 自动选取包。
- `sidecar/tests/test_tools_catalog.py:18`：always_on、五个旧工具及 badge 的直接断言。
- `ui/src/components/settings/SettingsLlmTab.tsx:677`：已有 saveProfile(activate)，保存/激活分支均只更新 UI 状态，错误在内部捕获，无结构化步骤返回。

## 决策与验证边界

“当前代码没有提供该契约”与“新设计不可能实现”不同：前者要求把新增协议/依赖工作写进 S0，而不是否定复用 Host/bridge/领域服务的架构。S1/S2 的接口缺口则实质改变进入条件，故明确阻塞，不仅列风险。

不能通过简单放宽所有未知字段解决旧二进制兼容；也不能通过文档宣布 full-only 或禁止预加载代替代码门禁。上述均已写进设计及退出条件，仍待实施和组合测试。

本轮只修订文档、需求/约束及决策索引。未改变运行代码、版本、Sprint、features 或真实应用状态。
