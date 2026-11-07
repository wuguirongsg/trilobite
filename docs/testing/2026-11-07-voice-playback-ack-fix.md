# 语音结束事件与实际播放完成回执修复

状态：FIX，0.4.52 → 0.4.53。实现与自动化/隔离原生验证通过；真实供应商TTS、麦克风、全部页面演示复测仍待用户完整加载新包，feat-robot-speech-tool的passes不变。

## 原因与证据边界

本日22:29轮的sentence_end已经被前端消费，playing=false后却没有speech_ack。原PcmPlayer以`marker.end <= AudioContext.currentTime + 0.002`判断完成；最后的onended若发生在时钟显示值仍略小于排程结束时，会漏掉marker，且没有后续节点再检查它。结束标记在最后节点结束后才登记时，同样可能挂起。它也可能仅因时钟前进而过早确认尚未收到ended的早期节点。

确定性回归先红后绿：四种测试在旧实现失败，覆盖落后时钟、晚登记、跨句边界/结束事件乱序、停止后旧回调；修复后全部通过。独立WKWebView以真实AudioContext/HTTP路由/机器人精简ReAct、假模型及静音PCM验证：注入6ms时钟偏差，旧实现第1段tail=2.617、最后onended看到currentTime约2.612667，playing=false但没有完成回调/ack，10秒仍speech_playback，12秒测试截止。相同偏差的修复实现14段全部播完，14个结束事件/marker完成/ack齐全，约36160ms正常完成。偏差是受控故障注入，不等于测得用户设备当时恰好偏差6ms。

22:32轮另有“后端已生成结束标记，前端未消费”的现象。无偏差的旧实现8段原生测试没有复现该现象，不能宣称已查明供应商、HTTP或WebKit内部唯一原因；本次针对链路加入独立解析、传输心跳和分段日志，并保持真实完成条件。若真实供应商仍复现，可直接区分生成/输出/收到/消费/marker/ack各阶段。

## 改动

- PcmPlayer给实际排程节点编号，按onended推进本段完成边界，等待所有属于本段的先前节点结束；后续段节点不阻塞前段marker。当前音频时钟仅用于排程/播放背压，不再决定“已播完”。停止清除marker并换代，晚到旧回调不确认任何新段落。
- dialogueEvents在持续读取HTTP的pump里解码并解析NDJSON，先记录sentence_end_received，再独立交给有序播放消费者。保留8MiB预读上限、2M字符未完成帧上限、网络错误传播及abort清理。结束事件解析不再跟着PCM append的等待延后。
- 语音HTTP在空闲等待时每2秒发一个heartbeat，只维持传输活动；前端读流层丢弃心跳，不发声、不生成完成回执、不占工具次数。跨心跳保留同一个队列waiter，关闭时取消并收尾，末尾事件只消费一次。响应增加no-transform和X-Accel-Buffering:no。
- 后端记录sentence_end generated/output，前端记录received/原有消费事件/marker registered/completed/ack。均为身份、段号、大小等元数据，不输出语音原文、PCM或凭据。
- 保留每段120字/120秒、先核对导航completed、实际播放完成后才ack、插话停止、精简工具和显式B桥；未恢复工具总量/总时长限制，未修改机器人外观。

## 验证

- 后端473项通过：voice_*、speech_tool、Host契约、共享ReAct、权限/审批和相关主Agent回归。
- 前端16文件184项通过：包含6项真实PcmPlayer契约测试、21项dialogue测试、主旁白及语音会话回归。新增分片UTF-8/结束标记在播放消费者暂停时仍被解析，心跳不变成语音；后端新增多次心跳后不丢末尾事件、关闭后清理worker/队列等待的检查。
- 原生：上述旧版受控失败/修复版14段成功；约2.7秒打断测试及时停止，0次ack、打断后0次ack、无错误，未复活旧播放。仅假模型/静音PCM，不访问真实麦克风、任务、B目标或供应商。
- UI TypeScript/生产构建、版本一致性与diff检查通过；Tauri debug app构建成功，Info.plist版本0.4.53，已核对本次companion.html对应的全部JS资源在原生二进制内。包路径target/debug/bundle/macos/Trilobite.app。

隔离探针位于本机/tmp/tlb_ack_probe{.py,.swift,.html,.js}，修复后原生记录/tmp/tlb_ack_fixed.log和/tmp/tlb_ack_interrupted.log；服务仅绑定127.0.0.1:39583、使用全新临时数据目录和fixture凭据，测试后退出。测试没有启停用户应用或真实目标。
