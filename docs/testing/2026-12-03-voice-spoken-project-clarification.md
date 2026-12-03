# 语音项目近音澄清与未提交动作恢复

状态：FIX implemented，0.4.142 → 0.4.143。自动测试与实际日志诊断不等于真实麦克风/ASR/模型组合验收，features 状态不变。

## 现场

来源：开发数据根语音账本 `~/.trilobite-dev/memory/events-v1/voice-turns.jsonl`，时间为 Asia/Shanghai。

- 13:04–13:05，用户的 Trilobite 被转写成 `Trial by`；请求 `09e8223e-2d7c-4045-8918-e59acfc4ddb3` 列出全部七个项目、反复检索，然后问“你说的应该是 Trilobite 吧”。上下文还把公司资料中的《柯赛标识_AI智能体落地方案_v3.pptx》当成目标，尽管用户后来明确纠正项目。
- 13:05 用户再次确认 Trilobite，机器人仍围绕旧 PPT 判断目录里没有目标；用户补充“out output目录”后，才读到发布会文稿。
- 截图请求 `76eb97af-3a87-41bf-9bb7-7133175f6dd5`，先因语音项目与工作区不同返回 workspace_project_mismatch。随后 open_target 成功切换工作区，但再次 open_workspace_file 复用了旧任务 `98a13dfc…`，查询未提交动作 `1487604a…` 得到 unknown，最终 no_progress。
- 13:08 新请求在纠正 `out/` 为 `output/` 后成功打开文稿，回执 completed。不能将前面的 unknown 当作文件不存在，也不能将所有问题都归因于 ASR。

## 优化

### 语音语义与澄清提示词

在 TOOL_PROMPT 和 list_projects 工具说明中明确：用户输入可能是语音识别转写，近音词、英文拆词及空格不可靠；先结合最近任务、用户纠正与真实候选考虑误识别。口语自我修正采用最后明确说法，再核对真实路径。没有加入 Travel bite → Trilobite 的固定替换表，没有更改或声称改善底层 ASR 模型精度。

有一个可信候选时优先简短是非题；有多个时按真实名称加用途，提供通常两个、必要时三个编号选项，一次只澄清一个关键歧义。不得朗读整张项目表要求用户重念英文。项目已明确/已确认就继续，不新增项目切换或读取授权，也不把连续演讲改成每页询问。短答对应最近尚未回答的问题，不是危险操作授权；项目和文档身份分开核对，不以旧文件替代最新目标。

### 无命中时给真实候选

list_projects 的非空 query 在第一页无命中时，额外读取 Host 未过滤目录第一页，放在单独的 candidate_projects 中；原 projects 保持空、total 保持原值，并返回 heard_query、candidate_total、candidate_next_offset 与澄清提示。候选不是近音匹配结论，不自动选择/切换项目。未显示的候选可去掉 query 后按分页读取；正常命中、空查询和后续分页不额外回退。

### 简短回答入口

接话判断仅在最近一条上下文确实为助手的判断题/选择题时，将“对/不是/第一个/第二个”等短答按完整回应处理，跳过额外 Jev 往返。强规则已有第三方/明确接话结论仍优先。最近消息为用户的新任务、普通陈述、开放问题时，不把旧选择题继续当成待答问题。该规则只路由发言，不把序号映射成项目、更不执行操作。

### 修复项目切换后无法再次打开

0.4.142 的项目匹配预检查没有显式记录“未提交”，而 APP_ACTIONS 的 query_status 对所有已结束本地任务都查询 Host；动作去重又复用了旧任务，造成未提交→unknown→重复停止。

本次预检查拒绝明确返回 submission_status=not_submitted。查询这类任务保留原拒绝，不查不存在的 Host 动作；新的工具调用可以重新核对已修正的工作区并首次提交。相同调用仍保持幂等。真正 POST 超时、丢响应或 accepted 的动作仍只查回执，不因本次修复自动重发。

## 验证

修复前新增的两条回归均失败，分别复现“候选信息缺失”和“预检查失败被查询成unknown”；修复后定向后端69项通过。完整语音回归 **610 passed**（122.14秒，1条既有Starlette弃用警告）。前端接话/判定模型/语音对话 **56 passed**，覆盖肯定、否定、编号与英文短答，以及已被用户新发言取代的旧问题、开放问题和含“是否/是不是”的普通陈述。TypeScript、0.4.143版本一致性、git diff --check与生产构建通过（57.90秒，有既有资源体积提示）。Cargo.lock通过离线cargo update仅同步本地包版本。

```sh
rtk proxy sidecar/.venv/bin/python -m pytest sidecar/tests/test_voice*.py -q
rtk proxy pnpm --dir ui exec vitest run src/lib/voice/addresseeJev.test.ts src/lib/voice/addressee.test.ts src/lib/voice/dialogue.test.ts
rtk proxy pnpm --dir ui exec tsc --noEmit
rtk proxy pnpm version:check
rtk proxy pnpm --dir ui build
```

原生验收建议：让 ASR 转写为近音名称，机器人应先给真实候选做一次简短确认；回答“是/第二个”应进入下一轮并使用真实项目ID。再验证工作区项目不一致→导航成功→重新打开成功，不能停在不存在的未知动作回执。需完整重启应用及sidecar加载新版。
