# 展示页面与动态扩展编写规范 v1（experimental）

日期：2026-11-16。配套[第二阶段架构计划](2026-11-16-presentation-runtime-phase2.md)。SDK/模板与通用工具首版已实现；运行时`describe`返回的schema与模板是具体接口真源，真实Agent和跨平台验收见[记录](../testing/2026-11-16-presentation-runtime.md)。

## 1. Agent 的标准工作顺序

1. 判断 Markdown 是否足够；需要拖动、参数、空间关系或动态演示时才创建交互页面。
2. 调用展示领域 describe，取得当前 SDK/模板版本、构建模式和可用权限。
3. 查已有运行时缓存/扩展资料，必要时检索候选库的官方文档；选择能满足任务的最小依赖。
4. 选布局模板，声明依赖、文件、初始状态和适配器，保存为草稿。库依赖和领域代码都留在包中。
5. prepare 获取并锁定依赖、组装/构建；validate 检查日志、实际画面和一次关键交互/状态往返。
6. 修正有证据的问题后重新验证；验证成功的源码/资源 hash 与提交包必须一致。
7. commit 保存不可变版本，再 show；语音只简述结论/如何交互，不能提前说“页面已经打开”。

普通任务不需要修改应用源码、安装产品插件或编辑用户项目依赖。真实 Agent 端到端验收禁止预先写好某个库的完整 adapter 供其直接假装动态生成。

## 2. 页面结构与样式框架

### 布局模板

| 模板 | 内容顺序 | 适用情况 |
|---|---|---|
| document | 标题/摘要 → 正文 → 必要图形/表格 | 长说明、图文报告 |
| explain | 标题/问题 → 主要图形 → 参数/解释 → 结论 | 语音讲解、数学实验 |
| explore | 场景/画布 → 精简操作 → 检查/解释面板 | 模型浏览、复杂交互 |

模板给出内容槽位、响应式和状态规则，不内置几何/化学/三维库，不强制所有页面同一排版。单页可混排 Markdown 与一个或多个交互模块；初版通过页面代码组合，不另建庞大 block DSL。

### 视觉规则

- 继承现有结果窗口视觉：少边框、无装饰性投影，以字重与间距组织内容；不修改全局 DESIGN/PRODUCT 或其他页面。
- SDK 将可信主题的白名单值映射为 `--presentation-background/foreground/muted/surface/border/primary/error` 等局部变量。浅/深色变化和字号变化通过宿主消息传入，不读取父 DOM。
- 提供版本化基础 CSS；页面使用模板类与语义 HTML，额外 CSS 仅作用于自身包。禁止全局任意样式框架、远程字体和运行时 Tailwind CDN。
- 正文沿用当前结果窗口约 14.5px / 1.75、70ch 的阅读尺度；图形区域可放宽，不以正文宽度强行裁切画布。系统字体、清晰公式/单位、长内容可滚动。
- 宽窗口主图与参数区可并列；640px 桌面小窗口改上下排列。代码/表格允许局部滚动，页面不得水平溢出；不把本期桌面范围扩大为移动端产品。
- 控件复用基础 button、label/input/range/select、tabs/details、table 和状态消息。键盘可操作、可见焦点、辅助标签、正文对比度合格；颜色不单独承担科学语义。
- 必备状态：准备中、校验中、可用、保存中/已保存、失败/重试、资源缺失、只读预览。信息表达给用户，不在页面塞入内部调用栈/包管理日志。
- 科学图形有坐标、单位、图例与必要解释；保留参数初值/重置入口；改变参数后说明文字与图形同步。

## 3. 包内适配器协议

以下是v1接口形状；状态schema和版本放在manifest，动作schema在register登记。例子不绑定任何领域库：

```ts
const runtime = await Presentation.connect();
runtime.register({
  actions: {
    set_parameters: {
      inputSchema: {/* task-specific finite parameters */},
      async run(args, context) {
        context.signal.throwIfAborted();
        // Use this package's library to update actual content.
        // Wait for the corresponding render to complete.
        return { summary: "参数已更新" };
      }
    }
  },
  serialize() { return {/* domain data, not DOM/library objects */}; },
  async restore(snapshot) { /* validate and restore domain state */ },
  async suspend() { /* stop animation and work */ },
  async dispose() { /* remove listeners, Worker and GPU resources */ }
});
// Only after the library, initial state, layout and first frame are usable:
runtime.ready({ summary: "可修改参数并观察变化" });
```

- 动作只有数据输入，不接受 JS 字符串、代码 eval、任意 Host 路径/URL。宿主通过固定 act 工具传递，不把每个专业动作注册成常驻模型工具。
- 参数/schema/状态都有限额，禁止非有限数值、循环对象、函数、DOM 和未经声明的远程 `$ref`。schema 与描述也属于生成内容，不能赋予 Host 权限。
- 任意库对象不能通用 JSON 序列化。数学页通常存公式/构造说明、点/参数、视区；三维页存模型资源引用/变换/相机；重建逻辑属于包内 adapter。
- 支持范围明确声明：可控动作、可恢复状态、可导出类型、在线依赖；不支持恢复时只保证初始数据和预览，不假装具有完整续编辑能力。
- SDK 负责协议版本协商、端口、消息 envelope、超时和取消；生成代码不自行构造 Host 通用调用。
- action 回执必须对应实际执行/首帧；宿主另外核对当前实例身份。画面更新完成和音频播完保持不同回执。

## 4. 状态、交互与用户控制

- 用户事件以语义数据发送，如参数变化、选择对象、请求解释；mousemove/逐帧动画仅在本地处理。
- 连续拖动事件合并，结束时提交 checkpoint；状态递增 state_seq。Agent 控制携带 expected_state_seq，冲突先观察当前值。
- 用户正在拖动/编辑时暂停会覆盖同一对象的 Agent 步骤。继续讲解以最新状态为依据，不把页面事件自动视为用户提出的新目标。
- 历史交付版本保持原样，恢复探索状态是显式操作；“重置”回到该版本初始状态，不删除原结果。
- 页面挂起/关闭后停止定时器、Worker、动画循环；宿主同时撤销旧端口/资源 lease，失联页面不能写 checkpoint。
- 需要重建/修复内容时先开新草稿再提交新版本；不让读取历史触发 Agent 重新获取依赖或执行原任务。

## 5. 依赖和资源规则

- 只声明需要的公共 registry 包与资源入口；服务解析并固定版本与传递依赖。SDK、模板和构建器版本一起记录。
- 禁止在页面临时插入 CDN script、请求浮动 latest、引入安装脚本/原生插件、读取宿主 node_modules 或复用父页面库对象。
- 用受管静态资源映射或可信 esbuild 构建；图片、纹理、字体、模型、Worker、WASM 必须列入资源图。跨域隔离/SharedArrayBuffer 等特殊要求显式报告，首版不保证支持。
- 默认禁止 eval/动态 Function；优先使用可在 CSP 下工作的 API或预构建代码。库需要放宽限制时返回具体兼容性缺口，不自动扩大整个结果窗口权限。
- v1不支持在线数据域名授权；资源必须全部归档。WASM用`manifest.wasm=true`，仅放行WASM编译而不放开JS eval；跨源隔离/SharedArrayBuffer仍不支持。
- 所有资源在提交前校验；归档中保留必要内容与许可，不能仅保存某个缓存路径或远程 URL。

## 6. 验证回执的最低要求

| 层次 | 必须记录的证据 |
|---|---|
| 构建 | manifest/schema、依赖锁/文件 hash、资源是否完整、构建诊断 |
| 渲染 | ready、实际画面、控制台错误、窄/宽窗口的必要检查 |
| 交互 | 至少一个真实用户输入、领域对象实际变化、一个 Agent 动作回执 |
| 状态 | serialize→销毁→新实例 restore；初始状态与检查点区分 |
| 领域 | 参数范围、有限值、样例计算或科学约束；截图不能证明数学结论 |
| 边界 | 旧消息/错误 schema 被拒绝，外网/父 DOM/Host 通道按策略限制 |

验证代码在隔离页面中执行，页面自报断言作为补充，不构成 Host 安全证明。宿主自行采集日志/截图/实例回执。记录验证的包 hash，提交后不能悄悄替换代码。

本轮 JSXGraph 探针出现过“数值正确但曲线路径为空”，进一步说明仅检查 ready、DOM 节点存在或函数值都不足够；详见探针记录。规范既约束 Agent 产物，也约束我们对“完成”的判断。
