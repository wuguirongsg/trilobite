# V01/V02：语音查询任务与插话生命周期分离

日期：2026-10-29。状态：**experimental，阶段1代码已接线；真实工具/模型工具循环与原生组合验收尚未交付**。计划见 `docs/design/2026-10-29-voice-tools-and-b-orchestration.md`。

## 本次实现

- 新增 `voice/tool_tasks.py`：服务端持有语音session、轮次版本、不可变查询作用域快照、独立async查询任务、幂等回执、有界结果与事件收件箱。取消/超时只在实际适配器清理结束后发布终态；清理未结束时返回cancel_requested，不能假报已停止。
- 查询任务与回答的HTTP/LLM/TTS任务分开：取消等待查询的回答不取消查询，新轮可按tool_task_id读取完成结果；同一轮次/call_id重试返回同一ID。每session并发2、最多128条回执，最多8个会话；默认30秒deadline含排队时间、16KiB UTF-8安全结果上限、120秒结果TTL，终态事件最多128条。
- `<数据根>/voice/query-jobs.sqlite3`只保存task_id/session_id/status/updated_at；不保存参数、结果或语音正文。管理器初始化时将旧queued/running标interrupted，不重放。内存结果与会话随关闭释放，日志与轮转沿既有设施；元数据终态最多保留1024条。在途记录不会被裁掉。
- 连续ASR完成鉴权及上游初始化后创建服务端随机session_id，在ready消息返回。前端经VoiceLoop交给VoiceDialogue；新回答带session_id/turn_revision，旧录音设置及未带session的纯对谈契约保持兼容。未绑定session的旧路径仍只有无工具直答能力。
- `/voice/interrupt`先推进轮次版本、撤销旧回答所有权，再取消该回答并释放合成租约；不取消独立查询。新轮无须等待旧查询完成。迟到的旧POST无法再启动；迟到的中断不影响更新轮次。
- `/voice/queries/results`要求当前session/window/turn/revision，并按after_seq读取事件；`/voice/queries/cancel`只取消该session内指定查询；`/voice/session/close`清理语音查询与回答。沿用独立voice Bearer鉴权，没有新增可执行任意查询的HTTP submit入口。
- 所有新回答事件回带session/turn_revision；前端在送入PCM播放器前同时核对会话、轮次和request_id。工具结果只进入查询收件箱，未接自动播报，不会让旧声音恢复。
- 语音停止、窗口隐藏（既有Hook）、ASR断线/取消及sidecar正常shutdown均清理会话自有资源。语音关闭入口不调用B/A取消。应用整体退出仍走既有B/A生命周期，不宣称B可以跨sidecar退出继续运行。

## 处理的竞态

1. 查询已接受后回答被打断：回答取消，而查询保持running；新轮能拿到同一份结果。
2. 插话先于旧dialogue POST到达：轮次版本作为失效记录，拒绝旧请求。
3. 工具已完成后晚到取消：保留succeeded事实，不覆盖为cancelled。
4. 查询正在清理时HTTP断开/再次关闭：管理器持有唯一关闭任务并shield，不重复取消适配器的finally。
5. 查询还未运行时收到取消：done回调负责终态登记，避免未进入协程就跳过finally。
6. shutdown已发起而排队任务先获执行机会：同步失效所有session，执行前再次检查closed/scope，未开始的操作不能抢跑。
7. 插话与回答HTTP断开同时取消：只发一次Task.cancel，不能第二次取消LLM/TTS流关闭过程；任务尚未运行即取消也回收合成租约。

## 自动化证据

后端组合：**138 passed**（tool_tasks/dialogue/service/providers/duplex/expression/commentary）。覆盖独立等待取消、幂等、两个并发槽、排队和运行deadline、取消待清理、结果截断/TTL、安全错误、窗口/作用域/轮次隔离、真实子进程terminate并wait回收、关闭等待方断线、容量边界、元数据恢复，以及旧音频/旧POST/旧中断与查询结果续取。

集成测试使用实际VoiceService/任务管理器/路由及可控异步查询；模型与供应商生成使用替身，不产生真实付费调用。连续ASR既有WebSocket夹具确认ready包含服务端session_id、停止后会话释放。未修改真实B目标、数据根或用户语音配置。

前端定向：**97 passed**（voice、uiLogger、VoiceSession Hook/状态）；TypeScript与生产构建通过，git diff --check通过。覆盖session从ready传递、1→中断2→新回答3的轮次推进、插话不发query cancel、停止仅一次session close、迟到音频和会话/轮次不匹配拒绝、既有识别边界/回声/连续采集/播放回归。

## 限制与后续

- **还没有接实际目录/文件/网络/时间/只读Shell工具，也没有bind_tools/ReAct、记忆、B派单或主动结果通知。** 查询operation只有可信内部异步适配器接口；没有对用户开放测试慢查询或任意代码执行端点。
- 作用域初始为空，只是不可变的能力快照；V03/V05必须从Host核对项目/根/权限后绑定，不能把UI或模型的路径直接当作授权。
- 管理器不能强制停止任意不合作的协程或线程；适配器必须await真实I/O并在finally回收worker。真实子进程测试仅验证该生命周期合同，不等于已交付受限Shell/进程树隔离。V03接具体worker时继续验收强制deadline/子树清理，不以to_thread取消冒充终止。
- 结果读取是基础收件箱，不自动根据自然语言判断“别查了”，不自动把查询结果注入模型。当前模型仍只使用本次语音历史；这些分别在V03/V04/V07完成。
- V01/V02在features.json登记experimental，passes保持false，待实际工具及原生组合补齐验收；旧语音、B等条目不改为完成。

## 原生回归与下一步

先完整退出/重启本分支应用和sidecar，沿用现有模型/豆包配置，验证普通多轮聊天、说话中插话、结束后重开、隐藏/再显示窗口、错误后资源释放。该短测只验证新session契约没有破坏现有语音，不能证明尚未接入的工具体验。

下一阶段按V03→V04接可信只读工具、实际worker和有界ReAct；届时再用“慢查询中问现在几点”“只看Python文件”“别查了”完成真实模型/麦克风验收。B仍在V06接入，日常语音不写进目标推进历史。
