# 伙伴工具重复报错核查

2026-10-25，VERIFY。用户先询问新增工具是否适用；本轮只查原因和复现，未修改运行代码、未启动自主执行，未改变feature状态。

## 工具清单

无项目B的跨项目访问入口主要是 `list_projects`（目录）、`inspect_project`（项目目标/需求/任务/材料摘要）、`read_project_file`（显式project_id只读目录/文本）、`switch_project`（当前B轮次选择项目，复用既有read/edit/shell及项目工具）。普通未绑定用户对话另有 `suggest_project_binding` 建议卡，不能自动代用户绑定。

`goal_work_ledger` 与 `goal_procedure` 分别是目标账本和工作流程管理工具，不属于跨项目访问工具。近期新增的A状态/修订工具也属于任务控制而非项目访问。

## 实际证据

以SQLite `mode=ro` 读取用户开发库，仅抽取公开工具事件的名称、参数存在性/长度和错误；未读隐藏思考，未改用户库。对应运行：`3c379729-317c-4167-b6fa-99aab57e29aa`。

- `inspect_project` 1次、`switch_project` 1次，均成功；这两个截图不能据以认定项目访问路径失效。
- `goal_procedure save` 5次失败：4次`invalid_procedure_revision`的参数均未带`reason`；另1次正文缺`actions`。后续补`reason`且使用expected_revision=0，保存成功。
- `goal_work_ledger append`的summary为581字符，报`invalid_work_summary`；后续110字符摘要保存成功。另一个近期checkpoint的summary为531字符，也触发同样错误。

源码：`companion_procedures.py`中版本、reason非空/长度、request_key非空/长度被合并为`invalid_procedure_revision`；该错误不等同于真实并发版本冲突（后者是`procedure_revision_conflict`）。`companion_work_ledger.py`要求summary非空且不超过400字符。

在临时库复现：完整合法流程但reason为空时，expected_revision=0和1均报`invalid_procedure_revision`；补reason后0成功。summary581失败、100成功。未调用外部服务或模型。

模型实际收到的工具schema两个都只required operation：reason默认空、summary默认空且无maxLength，procedure为宽泛dict/nullable，没有公开GoalProcedure的嵌套必填结构。现有单测常直接提供合法完整参数，未充分验证模型可见契约及错误修正路径。

## 后续建议（planned，尚未实施）

1. 保留跨项目发现/检查/切换，主要执行路径统一为目录→项目检查→切换→复用现有工具；只读快捷入口按需使用，避免重复调查。
2. 对流程保存/账本追加等不同operation公开对应必填字段、长度和结构，避免只在持久层拒绝。
3. 分开返回reason缺失、摘要超长、正文缺字段和真实版本冲突；提供具体修正办法。真实版本冲突应先read再基于当前版本修订，不通过猜测/去掉并发检查解决。
4. 账本保留短摘要+data正文，不默默丢弃或截断原始资料；添加从模型可见schema到实际工具调用、失败反馈再修正成功的测试。

应先修这两项已复现的契约缺陷，再继续R04/R05；不能把重复报错全归因于模型能力或通过增加更多工具处理。
