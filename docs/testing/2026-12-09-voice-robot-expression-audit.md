# 语音机器人持续闭眼排查

日期：2026-12-09。阶段：VERIFY。状态：诊断后已授权修复，代码 implemented（0.4.143→0.4.144）；原生语音观感仍待验收，features 不变。

用户反馈：机器人说话时持续闭眼，期望表情随说话状态与内容变化。截图只有一帧，不能单独确定当时是 sleep、happy 还是瞬间眨眼；未读取当时运行快照，未做原生语音复现。

## 已确认

1. `companionEyeExpression.ts:37–43`：悬停、90秒困倦和180秒睡眠都在语音阶段判断前。`CompanionRobot.tsx:1348` 的状态唤醒仅依赖 desire mood；语音阶段、后端情绪更新不刷新 activityRef。实际说话可以被误当作无交互。
2. `companionEmotion.ts`：speaking 在 tension 低于负面阈值时仅按 warmth>=0.56 选择 happy，否则 curious；更高亲和/活力的 sparkle 分支位于其后，正常说话到不了。happy 本身是闭合弧线笑眼。一次成功工具刺激（weight=0.6）即可将基线 warmth 从0.5升到0.572；不代表该截图现场就是这一状态。
3. 情绪快照链路存在：dialogue.py发emotion → VoiceDialogue.onEmotion → useCompanionVoiceSession.setEmotion → CompanionWindow emotion prop → fromServerEmotion → selectEyeExpression。不是仅有一款眼型或整体未接线。
4. 内容输入目前是用户态度判定（敌意/赞扬/意外发现），取用户当前话语与上一句助手语境；在生成结束后后台执行、主要影响下一轮。当前回复逐句表达的疑问/认真/惊喜语气未作为眼型输入，不能据此宣称逐句内容表情已完成。
5. features.json 中 feat-companion-emotion-expression 仍为 experimental / passes=false，原生挂件与标题栏观感未验收。

## 验证

- 原有 companionEyeExpression.test.ts 与 companionEmotion.test.ts：2文件33项通过。
- 直接打包调用当前纯函数，voice=speaking、warmth分别0.5/0.572/0.7：无交互0秒分别curious/happy/happy；90秒全部drowsy；180秒全部sleep。探针位于临时目录，不改仓库测试。
- 普通眨眼为每3.8秒约0.14秒，不能独自解释持续闭眼。
- 原有测试覆盖语音阶段时 idleSeconds=0，未覆盖语音与90/180秒休息的交叉。

## 待修建议（planned）

- 将真实语音活动纳入休息计时，并保证聆听/思考/播报期间不进入困倦/睡眠；结束后从最后活动重新计时。
- 避免 speaking 将丰富情绪压缩成固定笑眼；保持紧急状态优先，以现有情绪选合适眼型。
- 若要逐句内容表达，需把本句实际语气与播放段关联，再合并持续情绪和行为状态；不要随机定时换脸。
- 增加语音/休息交叉验证，再在原生窗口持续对话超过3分钟验收。

## 后续修复（implemented，0.4.144）

- 语音交流优先于悬停和休眠；聆听/思考/播报期间持续刷新休息时间，语音开始及结束也刷新，退出会话后重新计算完整的90/180秒清醒/休眠周期。
- 普通亲和播报改为睁眼交流，保留兴奋星眼、压力疑惑和专注差异，避免 speaking 把它们压成固定闭合笑眼。真实告警及强负面情绪保留优先级，正常眨眼保留。
- 修复额外发现的接线遗漏：此前只有气泡传 emotion，普通挂件与工作台标题栏缺失；现在三处统一传后端快照与当前播放语气。快照清空时回到基线。
- 复用已有 sentence.tone，通过现有 PCM 边界 marker 在前段结束、对应音频即将播放时更新眼型；文字提前到达/没有音频不切表情。音频断流清空显示、同句续流恢复语气；取消/停止清空并忽略旧回调。没有增加模型调用，也不改变播放完成回执或工具执行授权。
- 语气对应眼型：疑问→curious、惊喜→surprised、认真→focused、轻松→attentive、兴奋→sparkle、不悦→unimpressed、低落→pleading；自然/未知语气回到持续情绪。当前普通回答仍沿用后端已有语气，不把这条接线宣称为新增的逐句语义分类器。

### 自动验证

- 修复前新增场景与更新预期共11项失败，确认能抓住旧实现缺陷；修复后定向6文件87项通过。
- 伙伴组件与语音客户端完整回归47文件519项通过，涵盖播放完成回执、取消、工具进度、情绪、动画时钟和新语气边界集成。
- 新集成测试使用真实 VoiceDialogue/PcmPlayer 与受控 AudioContext，检查网络提前到达、无音频、句间边界、同句断流恢复、插话及迟到回调。
- TypeScript检查、UI生产构建、设计检测（[]）、git diff --check通过。版本真源及派生位置由 scripts/version.mjs统一更新并检查为0.4.144。pnpm入口受本机Corepack联网/缓存限制，实际执行同一版本脚本的node入口；生产build也包含version check。

### 真实组件视觉检查

本机Chrome WebGL加载当前CompanionRobot，模拟Host desire与语音参数，在减少动态偏好下逐个检查亲和/认真/惊喜/疑问/兴奋/低落六态，每态同时展示216×264和118×144。已逐张查看 `output/playwright/voice-expression/state-0.png` 至 `state-5.png`，普通亲和为睁眼、各语气呈现对应现有眼型；receipt记录无页面错误。为截帧暂停预览帧循环，此证据不替代真实音频同步、普通动态或原生窗口验收。

### 待原生验收

加载0.4.144的UI并重开语音会话，连续对话超过3分钟，确认普通播报眼睛保持睁开；在气泡/挂件/工作台标题栏分别确认情绪跟随。检查有疑问、认真和惊喜语气的实际段落，表情不领先于播放；插话后不残留未播语气。结束语音后保持无鼠标交互，90秒困倦、180秒睡眠。真实麦克风、供应商和原生窗口组合仍未验收，feat-companion-emotion-expression保持false。
