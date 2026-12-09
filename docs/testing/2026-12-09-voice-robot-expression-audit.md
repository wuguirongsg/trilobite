# 语音机器人持续闭眼排查

日期：2026-12-09。阶段：VERIFY。状态：已确认源码缺陷，修复 planned；未改运行代码，版本 0.4.143、features 不变。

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
