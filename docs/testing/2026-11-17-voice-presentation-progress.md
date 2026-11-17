# 数学讲解实测：静默等待与 presentation 重试修复

日期：2026-11-17。阶段：BUILD/FIX。版本：**0.4.86 → 0.4.87**。状态：experimental；真实会话诊断已完成，修复后的真实麦克风/供应商组合仍待复测。

## 实际会话证据

用户截图对应`2351a5b5a8694556a802d9ce80559395`语音段，2026-11-17 10:11–10:34。只读核对开发实例的`voice-turns.jsonl`、sidecar结构化日志、展示草稿和job回执；没有修改原会话/历史结果、启动麦克风或提取凭据。

| 请求时刻 | 记录跨度 | 实际调用与异常 |
|---|---|---|
| 10:15:25 | 186.75秒，14次工具 | 屏幕识别单次104895ms；正常保存、校验、展示成功，之后用户拖动使旧state_seq动作被拒绝，旧实现仅显示query_failed |
| 10:18:57 | 199.25秒，28次工具 | presentation包含4份草稿、4次prepare、14次status、3次validate；3次就绪超时后重建，末份停在prepared |
| **10:25:00（截图轮次）** | **167.28秒，23次工具** | presentation共14次：draft6、cancel3、prepare1、validate1、status3；另有截屏22秒、Python/文件/Shell中转和授权/范围失败。工具累计47.8秒，剩余包含模型生成、轮次往返与编排；不能把整段都算成构建耗时 |
| 10:30:10 | 180.39秒，32次工具 | 4次draft/validate、8次status；SVG文字校验失败后最终保存并展示，inspect/act也实际成功，但初次动作遇用户改动冲突 |
| 10:33:21 | 70.70秒，13次工具 | 新一轮没有复用刚展示的图，又重建；把checks误传validate，后因普通script中顶层await导致就绪超时 |

10:25轮日志在10:25:07输出带播放ID的段落合成结束，直到10:27:46才出现下一段句子；该159秒间隔是服务事件间隔，不等同于精确扬声器静默时长。截图里的`args.raw`是历史参数摘要截断后无法解析的展示形式，不能仅据此判定原始模型JSON已截断。

这段会话的15份草稿全部为**static-assets、依赖数量0**，使用原生SVG；没有进入JSXGraph/Excalidraw下载或Node打包。因此慢的主因是视觉识别、模型生成/修正、协议错误和校验重试，不是领域库安装。曾重截生成讲解面板作为题目资料，存在把自身输出再当原始证据的问题；几何关系错误也不能靠“页面ready”证明正确。

## 修复内容

1. **运行时进度**：新增请求局部`VoiceProgress`，模型正在生成工具参数、核对权限、执行工具/等待回执时发送`tool_progress`。只给公开步骤/标签/状态/耗时，不给参数、源码或虚构百分比。正在生成页面与已经进入校验分别表达。
2. **定期短播报**：已有工具活动、约20秒没有播报时，通过现有PCM/播放ack链路报告当前真实阶段；已有语音忙碌时让出，不新增LLM调用。播放失败/未知不叠加重试，取消和旧轮次失效停止旧播报。进度音频使用status种类，播放确认仍保留，但不混入最终答案或下一轮助手正文。
3. **机器人显示器**：真实CanvasTexture在thinking分支显示步骤、当前阶段和已用秒数；失败/完成有文字。保持造型、配色、媒体/菜单和聆听/播报图形。工作台标题旁镜像标签，微型头部保留tooltip/无障碍文本。新轮次/结束/插话清空旧进度。
4. **减少往返**：prepare、validate及status最多等待25秒本步任务，快速完成直接返回终态，不必每步再问status。通常创建发布流程从`draft/prepare/status/validate/status/commit/show`减为`draft/prepare/validate/commit/show`；长任务仍可异步继续并查询，等待被打断不直接取消共享任务。
5. **可修正的错误**：主/语音展示入口返回具体字段校验诊断（不回显源码）、缺参和状态冲突恢复要求，替代笼统query_failed。describe增加可运行的通用SDK骨架、当前对话已有结果元数据；说明checks放draft、connect必须await、顶层await须module。继续讲解优先核对/控制已有结果，避免每轮重建。
6. **校验器修复**：SVG文字使用textContent并支持多匹配文字断言；selector存在性真实检查；语法/控制台错误提前报出。未按SDK就绪的页面返回connect/register/ready诊断，实际SVG path校验仍保持，不把line伪装为path。原题与自身生成结果的来源区分和领域约束检查加入语音规范。

周期播报只说明当时阶段，不保证任务提速到某个秒数；模型生成仍可能耗时，页面科学正确性需要独立断言。没有取消校验、提高授权档位或把原语音任务自动转交B。

## 验证

- 语音及相关后端：**427 passed, 2 skipped**；两个skip为显式真实浏览器检查，单独开启后通过。保留现有Starlette弃用警告。
- 显式Chromium/契约：**13 passed**；含SVG多匹配文字、立即语法诊断、状态往返/资源撤销和prepare/validate直接终态。
- 前端5个相关文件合计**45项通过**（44项组合回归后，dialogue新增1项再定向26项通过）：步骤身份/清理、机器人真实绘制分支、状态音频完整播放ack但不污染答案/下一轮。
- 慢工具集成测试走真实reply_events/react/VoiceSpeech/路由回执，模拟TTS和播放器ack、加速20秒定时；证明工具未完成时有status播报、不额外调用模型、取消后无旧事件。它不是真实麦克风/供应商听感验收。
- TypeScript/UI 0.4.87生产构建、source Host release构建和版本检查通过；保留原有UI chunk/动态import及13项Rust warning。
- 五张浏览器截图使用真实React/WebGL机器人、模拟native IPC/进度：桌面900×620、窄窗440×850、失败、英文长标签、reduced-motion截帧。page_errors=[]，detector一次`[]`；独立finish reviewer **ship，仅捕获的视觉范围**，documenter新增局部brief。

本地证据在`output/playwright/voice-progress/`：`audit.json`是脱离正文的计数/失败摘要；五张PNG和`receipt.json`是组件夹具。原尺寸118×144与放大354×432都核对过。夹具标题栏不是实际CompanionWindow完整CSS，故不据此声称10px/160px截断实际验收；静态截图也不证明reduced-motion下所有动作停止。此轮未修改全局设计系统。

复跑：

```sh
rtk proxy sidecar/.venv/bin/python -m pytest sidecar/tests/test_voice*.py sidecar/tests/test_presentations.py sidecar/tests/test_presentation_contract.py sidecar/tests/test_tool_packs.py -q
rtk proxy env TLB_PRESENTATION_BROWSER_TEST=1 sidecar/.venv/bin/python -m pytest sidecar/tests/test_presentations.py sidecar/tests/test_presentation_contract.py -q
rtk proxy npm --prefix ui test -- src/lib/voice/dialogue.test.ts src/components/companion/useCompanionVoiceSession.test.tsx src/components/companion/CompanionRobot.test.tsx src/components/companion/CompanionRobotHead.test.tsx src/components/companion/CompanionVoiceHistory.test.tsx
rtk proxy npm --prefix ui run build
rtk proxy node scripts/build-source-host.mjs --offline
rtk proxy node scripts/version.mjs check
```

Playwright CLI本机没有离线缓存，组件截图沿用项目已安装Python Playwright，没有额外安装CLI。版本使用同一`version.mjs bump`真源脚本派生，避免本机pnpm包装器自动安装干扰。

## 实机复测

完整加载新Host/UI/sidecar后，再用同一道题验证：屏幕识别/代码生成等待期间短播报和显示步骤；用户插话后旧状态停止；页面错误如实说明，修复后显示成功；说“继续讲”优先复用旧图。不要热混用旧常驻sidecar模块与新源码。

本次没有完整重新运行真实供应商、麦克风/扬声器和原生窗口，也没有Windows验收；语音/展示原有passes=false保持，第三阶段Excalidraw同步编排不因本次修复而完成。
