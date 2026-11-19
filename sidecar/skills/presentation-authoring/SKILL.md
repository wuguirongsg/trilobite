---
name: presentation-authoring
description: "创建可持久交互页面、数学或科学图形、Excalidraw白板，以及操作已有展示。用于presentation工具的模板、动态依赖、页面SDK、验证与历史恢复。"
version: "0.1.0"
---

# 交互结果编写

`presentation` 是主智能体和语音共用的展示入口。语音通过 `load_presentation` 读取本技能并绑定工具，主智能体通过 `load_tool_pack("presentation")` 绑定工具。当前调用的工具 schema 和回执决定可用操作。需要某个操作的完整参数时调用 `presentation(action="describe", args={"for_action":"act"})`，将 `act` 换成目标操作。

## 选择入口

- 长文、报告、表格与代码使用可用的 Markdown 结果工具，语音只讲结论与必要引导。
- 可编辑草图、流程图和白板使用 `whiteboard`，传标题与首组图元。模板负责按需构建、保存和展示。
- 参数实验、精确函数曲线、三维或 CAD 等使用通用交互页面流程。
- 外部页面用 `link` 保存 `title/url`。主智能体会请求展示，语音由展示回执确认。已有链接按固定版本 `show`，用户要求打开原网页时 `open_link`，以 Host 回执为准。

## 白板与已有页面

先从已有回执、`describe` 的 `existing_results` 或可用的结果检索工具定位目标。继续讲已显示的图时复用该结果。读取原题时沿用已确认的来源，再根据页面状态决定下一步。

`inspect` 的参数为 `result_id/revision`，返回当前 `state_seq` 和可用 `actions`。通用页面的 `act` 需要这六个字段。

```json
{
  "result_id": "从实际展示回执取得",
  "revision": 1,
  "operation": "focus_elements",
  "args": {"ids": ["节点ID"]},
  "expected_state_seq": 0,
  "request_id": "focus-step-1"
}
```

示例中的 ID、版本和状态序号必须替换成实际回执。`operation` 取 `inspect` 返回的动作名，内层 `args` 遵守该动作的 schema。

语音白板使用 `whiteboard_step`，传 `result_id/revision/expected_state_seq/step_id/operation/args/text`。`operation` 为 `apply_scene_patch` 时 `args` 是 `{add:[图元]}`，为 `focus_elements` 时是 `{ids:[图元ID]}`。`text` 最多 120 字。等待画面操作确认、场景保存和 `playback_completed=true` 后再推进。主智能体的普通调用只支持创建与显示白板，后续同步步骤需要活动语音轮次。

活动实例使用最初展示时的 `revision`，后续保存的修订通过回执 `result` 返回，供历史重开。用户编辑导致 `state_changed` 时重新 `inspect`。提交结果未知时先核对状态。稳定操作 ID 用于关联同一步的回执。

## 编写交互页面

从 `describe` 返回的 `example_draft` 生命周期骨架修改，按 `draft → prepare → validate → commit → show` 执行。仅 `preparing/validating` 时使用 `status` 继续等待。`checks` 在 `draft` 中声明，`prepare/validate` 只传实际 `draft_id`。校验失败后根据诊断修正为新草稿并复用已有源码。`commit` 表示保存成功，展示就绪需要独立回执。

模板使用产品主题与 `presentation-document/explain/explore`、`presentation-stage/controls`。document 适合正文，explain 适合图形与参数，explore 适合场景与精简操作。图形要有适当的标签、单位、重置和使用说明。

依赖使用精确 npm 版本。`static-assets` 以 `deps/<package>/<asset>` 相对路径引用，`browser-bundle` 使用 npm import，由受管构建器打包。根据目标库的官方文档核对浏览器构建方式，使用动态依赖服务获取资源。SDK 与 CSS 自动注入。WebAssembly 需要 `manifest.wasm=true` 并声明本地 loader/wasm 资源。v1 的资源和隔离协议支持本地受管依赖，涉及 SharedArrayBuffer、跨源隔离或在线服务时先核对实际支持情况。

### 页面 SDK

```javascript
const api = await Presentation.connect();
let state = { ...api.initialState };
// 在这里创建目标库的图形，并定义 render() 更新真实画面。
api.register({
  serialize: () => state,
  restore: async (value) => { state = { ...value }; render(); },
  actions: {},
  suspend: () => { /* 暂停动画 */ },
  dispose: () => { /* 释放图形资源 */ }
});
render();
await api.ready({ summary: "实际支持的交互方式" });
```

`connect()` 返回 Promise，必须 await。顶层 await 放在 `type="module"` 脚本内，普通 script 使用 async 函数。创建真实图形后调用 `ready()`。用户完成参数修改或拖动后调用 `api.changed()`，`restore` 要恢复画面与参数。

供智能体操作的动作注册为 `actions[操作名]={inputSchema,run}`。名字用小写字母、数字和下划线。`run` 更新数据与实际画面。state/actions 的有界 schema 支持 object/properties/required/additionalProperties 和基本类型，使用内联字段。

### 校验与交付

`checks` 支持选择器的 fill/click/text/svg_path，以及 `{action,args,state}`。函数图形检查真实曲线路径。验证至少一次有意义的交互与状态恢复，按返回的失败项修正。

以实际回执区分已保存、窗口请求已发送、页面 ready 和语音已播完。遇到阻碍说明已完成的阶段和具体原因。历史重开恢复固定结果与探索状态，新的讲解按当前用户要求开始。工具异常由正式工具的错误回执定位并修正，使用受管入口保持当前会话的来源和展示回执。
