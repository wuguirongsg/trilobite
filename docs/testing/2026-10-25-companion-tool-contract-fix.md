# 伙伴目标工具参数与错误反馈修复

2026-10-25，BUILD/FIX。用户确认优先修复前一轮核查的问题。状态：implemented，自动化通过；真实模型纠错行为待原生运行观察。

## 修改

- 保留 `goal_procedure` / `goal_work_ledger` 名称及原有扁平 `operation` 调用，不新增工具或更改数据库。
- 显式Pydantic参数模型向LLM公开摘要maxLength=400、请求key上限、版本语义及各operation的必填说明；调用入口再做按operation条件校验。顶层仍只静态required operation以兼容只读调用，不使用provider兼容性不明的条件schema。
- procedure由宽泛dict改为GoalProcedure结构，模型可见 `actions` 等完整必填字段及长度/条目/间隔约束；既有JSON对象调用格式兼容。
- 缺reason、缺data/summary/key、缺entry/template ID分别指出字段及修正办法；持久层同样细分，不再将reason缺失报成版本错误。
- 超长摘要明确反馈当前/最大字符数，要求短摘要+data完整正文；失败不保存、不移动检查点、不自动截断。
- 真实流程/检查点版本冲突返回expected/current并要求先read/list核对；并发比较、幂等key、阶段隔离保持原有语义，不自动覆盖新版本。

## 验证

- 新增15项契约回归：检查传给provider的实际OpenAI格式schema、嵌套必填结构、父工具实际调用漏reason失败→补齐成功→幂等重试；缺actions纠正；581字符摘要对append/checkpoint均失败且无残留→短摘要保存并保留全部data；真实版本冲突后重读修正；按operation必填和直接持久入口错误。
- 流程/账本/执行与新契约专项37 passed。
- 伙伴全套+工作区/准入+共享run/API/并发IO/取消/嵌套工具/审批组合：289 passed，6个需显式启用的跨语言夹具skip。此次无Rust改动，不重复Host构建。
- git diff检查通过；未访问用户运行库、未调用外部模型、未重启应用、feature状态不变。

## 使用验证

重启应用以加载新sidecar，然后让B继续原目标即可，不需要清空账本、旧流程或重建目标。关注保存流程是否能填写reason/完整actions；摘要超长时是否按提示将正文保留在data；发生真实并发冲突时是否重读当前版本而非猜0/1。

前置调查与用户实际错误证据见 `docs/testing/2026-10-25-companion-tool-contract-audit.md`。本修复不代替R04/R05自身变更落地或R11原生模型验收。
