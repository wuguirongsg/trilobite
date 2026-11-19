# 展示工具参数与共享技能修复

状态为 implemented / experimental。版本 0.4.99 → 0.4.100。

## 复现与修复

通过安装的 LangChain `convert_to_openai_tool(presentation)` 复现主智能体的导出参数为 `action:string`、`v__args:array`。用 `presentation.ainvoke` 传 `args:{}` 或 `v__args:[]` 均在进入展示服务前抛出 `unexpected keyword argument 'v__args'`。

- 主智能体显式使用与语音共用的 `PresentationRequest`，正常导出 `action` 枚举和对象类型的 `args`。测试覆盖省略默认参数和真实 LangChain 解析、调用路径。
- 为页面编写、作业查询、外链、固定结果引用、页面动作和白板复用建立逐操作参数模型。`describe(args={for_action:操作名})` 返回对应的完整 schema。绑定期间保留在模型工具说明中的紧凑参数表能在旧工具结果折叠后继续引导调用。
- 参数错误一次返回缺失或错误字段、必填字段及可直接调用的 schema 查询。动作状态序号与展示修订保持整数校验。
- 内置 `presentation-authoring` 技能是共享编写指南，覆盖场景路由、模板、动态库、SDK、校验和固定版本恢复。主智能体可以通过现有 `load_skill` 读取，`presentation.describe` 和语音 `load_presentation` 读取同一份内置正文。语音在成功取得指南后才绑定工具，作用域为本次请求。
- 工具包目录增加白板和 Excalidraw 的发现词。

## 验证

- 语音、展示、工具目录及技能相关回归为 500 passed、2 skipped。有一项测试客户端的既有弃用警告。
- 通过正式 `presentation.ainvoke` 完成草稿、准备、验证、提交、展示请求及外链保存。该回归替身负责浏览器验证和 Host 展示传输，检查未打开窗口时 `shown=false`，结果按主会话来源保存。
- 复现 Raft 截图的错误 `act` 参数，确认一次返回全部缺失字段，并能用回执中的查询取得目标参数 schema。
- 主智能体的 `load_skill.invoke` 成功读取并记住技能。产品技能解析器识别内置元数据；语音按需读取同一正文，跨请求加载状态独立。
- 扫描 47 个主智能体基础与工具包工具的导出参数，未发现 `v__args/v__kwargs` 别名。
- `git diff --check` 与版本一致性检查通过。pnpm 默认前置依赖检查遇到无 TTY 安装失败，使用 `--config.verify-deps-before-run=false` 正常运行原版本脚本。

## 验收范围

本次完成工具注册、共享参数校验和技能入口验证。真实模型、麦克风与原生窗口组合仍待加载新 sidecar 后复测。先前设计中的独立场景工具、活动句柄和 HTML 一次发布编排仍为 proposed。
