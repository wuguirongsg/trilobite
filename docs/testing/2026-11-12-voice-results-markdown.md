# 语音结果底座与 Markdown：第一阶段

日期：2026-11-12
状态：experimental，代码已接入；真实 Tauri 语音与原生保存对话框验收未执行，feat-voice-results-markdown 保持 passes=false。

## 实现

- 现有精简语音 ReAct 增加 present_markdown、list_voice_results、read_voice_result、show_voice_result，长正文放结构化工具参数，口语仍由提示词保持简短。前台模型输出预算由512提升到4096以容纳文档参数，语音正文与普通工具响应仍有原有有界检查。
- voice/results.sqlite3 保存正文、固定修订、来源 thread_id/turn_id 和幂等操作。同轮相同内容重试复用结果，修改已有文档要求 expected_revision；旧版本不覆盖。没有当前项目也可使用，路径来自应用数据根。
- 直接复用原 voice-turns.jsonl 中已有的稳定 turn_id，历史 DTO 暴露该 ID 并合并结果引用；已保存但没有完整助手语音行的结果生成可查看历史条目，不复制整个转写账本。历史读取结果元数据一次聚合，不加载全部正文；结果索引异常不遮住已有语音历史。
- 文档先保存，再发出 NDJSON result 事件，前端请求 Host 展示并回传独立回执；保存/展示/播完互不冒充。旧会话/轮次回执拒绝，取消时已保存结果保留；保存失败返回 saved=false，不发展示；展示回执传输失败不关闭麦克风。
- 独立结果窗口复用 companion.html 的专用 surface，和机器人媒体组件分开挂载；Host 只代理固定结果 read/thread/delete 与导出，不向结果窗口交付语音 token，不放宽 get_voice_context 的窗口白名单。
- 原语音回复下有固定版本结果卡、段内结果汇总，当前气泡有简短查看入口。结果窗口支持来源只读、复制、原生保存对话框导出、明确确认删除、收起和放大。历史重开不自动开麦或恢复旧工具；用户阅读旧结果时，新自动结果先提示；同一回复在用户关闭窗口后不因晚到更新自动重开。
- 删除清空该结果各版正文并保留历史墓碑，旧版本不能覆盖更新后版本或盲删更新后版本。Markdown 支持标题、列表、表格、普通代码；跳过原始 HTML。远程图片本版呈现为明确点击的链接，本地资源未附带则有说明；不承诺图片离线打包、Mermaid/D2 渲染或公式，这些不借用带当前项目依赖的预览器来伪装完成。

## 自动化证据

- 全量既有语音集合加首轮新测试：`sidecar/.venv/bin/python -m pytest sidecar/tests/test_voice*.py -q` → 396 passed。之后补保存失败/跨调用幂等与损坏索引降级测试，最终结果/线程/ReAct定向组合37 passed，覆盖新增9项结果测试。
- 前端最终5文件组合45 passed：VoiceResultWindow、CompanionVoiceHistory、CompanionBubble、useCompanionVoiceSession、voice/dialogue。覆盖真实 Markdown DOM、HTML/危险链接拒绝、固定版本打开/导出参数、旧读取乱序、新结果不覆盖历史、删除确认失败、收起不删、展示回执失败不结束语音。
- Host：cargo check --lib --offline 通过；最终 cargo test --lib voice_results::tests --offline → 1 passed，覆盖结果引用和受信文档导航限制，包含原生导出实现的编译。存在其他模块既有 warning，未在本轮顺带修改。
- TypeScript 与 UI 生产构建通过。最终生产构建完成；版本检查一致。仓库有既有大包提示。
- 版本：本轮执行版本脚本0.4.71→0.4.72；并行交付后当前真源与派生为0.4.73，保留该更高版本。pnpm包装器尝试依赖安装后因无TTY退出，实际递增使用同一 scripts/version.mjs；随后通过关闭脚本运行前自动安装的选项执行 pnpm version:check 并通过，未重装依赖或手改派生清单。
- git diff --check 通过。
- 源码模式Host的显式capability清单同步加入voice-results；原default与语音凭据窗口白名单未放宽。`node scripts/build-source-host.mjs --offline` release构建通过（9m33s），生成可加载的源码模式Host；未启动该Host、未操作真实麦克风。

## 浏览器视觉与交互检查

现有 Playwright CLI 无缓存且 npm 网络不可用，改用项目已安装的 Playwright Python 运行时。只使用合成数据和模拟原生 IPC，不读取用户真实对话或启动麦克风。

`output/playwright/voice-results/` 内保留 desktop.png、compact.png、dark.png、source.png、pending.png、history.png；1280×850与640×600检查无视口横向溢出，表格/代码和深浅主题可读；来源只读与新结果待查看行为确认；页面错误为0。主题截图在动画结束后采集；禁用热更新的旧缓存截图已被当前源码渲染替换。

Impeccable机械检查返回[]；独立finish reviewer审阅六张截图与相关源码，disposition=ship，无需修复的实质问题。导出改用原生对话框及展示ack故障降级后，reviewer再次对这两项行为给出ship。documenter仅新增 voice-results surface brief，未改全局设计/产品文档。

## 尚未通过的真实验收

1. 完整加载新Host/sidecar/UI后，对机器人说“比较这三个方案，完整报告展示在面板里，语音简单总结”。验证真实模型调用工具、窗口主动出现且语音不朗读整篇正文。
2. 关闭面板后继续说话；从机器人对话历史打开结果；结束语音和完全重启应用后仍能打开同一版本；普通历史查看不启动麦克风。
3. 生成时插话，确认无旧轮次抢占窗口；已保存文档仍可从原对话找回。选旧结果后新结果仅提示。
4. 原生窗口的保存对话框选择/取消与真实文件内容、复制、删除冲突、权限失败；Windows按交付范围独立验证。浏览器模拟不代替这些验收。

## 第二、三阶段

用户已确认第二阶段HTML交互必须先提供页面模板、样式/主题框架、组件与交互/状态/消息桥规范及示例检查；不能完全由Agent自行发挥。该要求已写入设计和验收，尚未安装/实施页面框架。第三阶段Excalidraw与语音同步仍planned。

并行伙伴目标/审核/失败处理相关变更不属于本次提交，保留原样。
