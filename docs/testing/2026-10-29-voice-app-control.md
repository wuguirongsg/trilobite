# 语音应用感知与操作5工具

日期：2026-10-29。状态：implemented / experimental。feat-voice-app-control保持passes=false，原生模型/桌面操作闭环待验。

## 本轮范围

接齐get_app_state/get_app_config/open_view/open_workspace_file/open_settings_tab。前两项和页面/设置导航无需绑定项目。三项操作复用既有tools/app_control.py动作构造、Host AppAction/持久回执/审计和UI桥；不引入任意UI脚本、设置写入、Shell或B身份。

- 严格枚举现有6个view和14个设置tab；模型不能传projectId/origin/任意动作类型。文件仅工作区相对路径，禁止绝对路径、反斜杠、冒号、点段和空段。
- Host凭据留父进程，I/O单次2秒，取消等待仍等待所拥有的线程实际结束。应用快照不自动注入旧内容，query_status刷新当下快照，不能以旧快照声称当前页面。
- 动作以session/原轮次/语义参数构造稳定幂等ID，reason不影响同意图去重。同轮不同tool_call_id不重复发，跨轮尚在途/accepted/提交未知时复用回执；已确认完成后新一轮明确请求可以再次执行。
- accepted只是已提交；只有receipt.status=completed才已打开；needs_user/dirty_document、rejected、failed、expired如实反馈。外层查询succeeded只表示拿到回执。POST响应丢失改查稳定actionId，不盲目重发。
- 插话保留已经开始的动作/回执等待，不自动回滚。cancel_query对已开始动作明确返回不能撤回；还在本地queued的可以取消。停止语音可能停止轮询，但不会撤销Host已接受的操作。新轮次回执查询不重新提交；旧轮次在文件快照等等待后发POST之前再次校验轮次，避免排队旧意图延迟导航。
- 在UI状态协议补可选workspaceProjectId（Rust/Python/TS兼容缺省），来自实际fileStore.projectId。文件动作带此目标，UI打开前与等待离开决定后都核对，文件加载中的既有revision保护保留。不选择项目/旧Host桥没有字段时文件打开失败关闭，不猜全局项目。dirty内容保留原needs_user保护。
- UI执行前检查expiresAt，防止旧accepted队列稍后被重放执行。只接已有导航，不承诺额外实现编辑器行定位行为。

## 当前项目来源的已知区分

代码核对确认：现有get_app_config.environment.projectId/workspacePath及get_app_state.activeProject来自旧全局Vault；UI工作区可独立选择registered project。此次文件导航使用workspaceProjectId并由既有项目文件命令验证真实读取范围，不能把UI传来的路径当授权。其余V03/V05本地查询仍沿用既有Host配置scope解析，本轮没有假称这些来源已统一；后续须为文件/记忆查询建立同源可信Host工作区快照。

## 验证

- 后端组合200 passed，已有Starlette/httpx弃用警告1条。覆盖5项schema、无需项目感知/导航、固定实际项目、坏路径拒绝、Host失败安全回执、同意图去重、响应丢失/accepted/未知状态不冒充完成、插话后复用在途任务、不能用cancel_query撤回已提交操作、旧轮次不新发导航、双重取消不遗留Host线程。
- 前端30 passed：appActions/appControl/fileStore，含过期不执行、项目不匹配拒绝、等待离开决定时项目变化不读取另一项目、现有未保存文件保护。
- Rust app_control::tests 10 passed，含schema/快照脱敏、Host幂等和accepted→ack语义，既有11条编译警告。
- TypeScript检查通过，生产UI构建与`cargo build --lib --bin tlb-tauri`通过；既有Vite包体/外置模块等警告不在本轮调整。
- 最后补回执刷新后更新已完成状态（使新轮次可再次明确导航）后，应用工具/语音ReAct定向34 passed。

命令：

```sh
# sidecar/
rtk proxy .venv/bin/python -m pytest tests/test_voice_app_tools.py tests/test_app_control_contract.py tests/test_voice_context_queries.py tests/test_voice_web_queries.py tests/test_voice_read_tools.py tests/test_voice_react.py tests/test_voice_tool_tasks.py tests/test_voice_dialogue.py tests/test_voice_service.py tests/test_voice_duplex.py tests/test_voice_providers.py -q
# ui/
rtk proxy npx vitest run src/lib/appActions.test.ts src/lib/appControl.test.ts src/stores/fileStore.test.ts
rtk proxy npx tsc --noEmit
rtk proxy npm run build
# src-tauri/
rtk proxy cargo test --lib app_control::tests
rtk proxy cargo build --lib --bin tlb-tauri
```

没有用真实模型执行导航或更动正在运行的用户页面/B任务；确定性工具/协议测试不替代原生模型选择意图和主窗口交互验收。TUI/机器人外观并行修改未动。

## 原生短测

需完整退出后启动最新开发版应用，让Host、UI、sidecar全量更新，只重启sidecar不足。重新开始语音：

1. 未选工作区项目时问“当前什么页面/模型配置？”，再要求“打开设置/模型设置”；不应因缺项目拒绝。
2. 在工作区选择一个项目，说“打开README.md”；应打开该项目文件，不能改开旧全局Vault的同名文件。
3. 有未保存内容时要求换文件或离开工作区，应提示先处理，不能丢稿或声称已打开。
4. 请求导航后插话，再问“刚才打开成功了吗”；应查实际回执、不重复提交。提到或讨论设置时不自行跳页。
5. 待打开期间切换工作区项目，应拒绝旧文件动作；离线/Host错误不假报完成。

确认这些后再决定该独立feature的完成状态；V05完整目标/项目桥接及V06 B仍按原计划。
