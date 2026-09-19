# 对话内深度分析（方案 2）

- **状态**：implemented（本分支）
- **日期**：2026-09-19
- **决定**：深度分析不再另起嵌套 `run_deep_analysis` 子运行；改为同一条 `/chat` 里流式取证，并用检查点记录主张。

## 目标

把「模板化、黑盒、单独跑完再总结」的深度分析，收成和计划模式同类的对话协议：

1. 思考、检索、读文件出现在主时间线。
2. 用户可随时改方向、推翻假设，不必等一张分析卡跑完。
3. 需要结构时提交检查点（主张 / 证据 / 反例 / 未决问题），而不是填方法相位表。

## 非目标

- 不删除 `sidecar/tlb_agent/deep_analysis/` 包；旧对话的 `DeepAnalysisCard` 继续只读渲染。
- 不把分析方法拆成 `create_plan` 步骤，也不做输入栏 Analysis 开关。
- 不重建钢人化 / 失败预演校验器；需要时用自然语言或检查点的反例栏表达。
- 不新增分析专用数据库。

## 协议

原因不清、多因素相互作用或存在竞争性解释时，Agent 在本对话里分析：

1. 先区分事实、推断、假设和未知项。
2. 证据不足再调用普通工具取证。
3. 形成可审阅主张后调用 `submit_analysis_checkpoint`。
4. 用户改方向、关键假设被推翻或证据不足时，先说明再继续；不要另起独立分析运行。

简单事实、直接读写、明确执行任务不必检查点。多步骤*产出*（写文件、改代码）仍走计划模式。

检查点可多次提交，后一次覆盖前一次的「当前判断」，历史快照冻结在时间线插入处。

## 工具

`submit_analysis_checkpoint`（仅 full 档）：

- `conclusion`：当前判断（可空，但与下列列表不能全空）
- `claims`：`{text, kind}`，`kind` ∈ `fact | inference | assumption | unknown`
- `evidence`：`{text, source?}`
- `objections`：反例或竞争性解释
- `unresolved_questions`：未决问题
- `method`：可选 `systems_thinking | first_principles | critical_thinking`

成功返回 JSON（含 `checkpoint_id`）。前端从工具输出解析快照，插入 `analysis` block；不隐藏思考和普通工具。

## 技能

内置 `analytical-thinking`：三种方法的原则手册，由 `smart_load_skills` 按问题命中，不强制每轮加载。

`deep-research` 不再调用 `run_deep_analysis`；因果/竞争性解释走本协议。

## 兼容

- 历史 `message.deepAnalysis` / `deep_analysis_*` 事件路径保留。
- 任务复盘：用户明确要求「深度分析」时，检查本轮是否提交过检查点（不再要求 `run_deep_analysis`）。旧 ledger 里的嵌套搜索记录仍可计为已取证。
