# 资料推理实测：SemVer 两版规范

本轮按[资料推理小试设计](../design/2026-11-24-graph-cognition-document-pilot.md)实现一个实验 CLI。选取真实公开资料 SemVer 1.0.0 和 2.0.0 的编号正文，分别保留 10 与 11 条原文及版次。两组使用相同正文范围，包含子条款，不含摘要和 FAQ。原网页及哈希在运行记录中可追查。 [SemVer 1.0.0](https://semver.org/spec/v1.0.0.html#semantic-versioning-specification-semver) · [SemVer 2.0.0](https://semver.org/spec/v2.0.0.html#semantic-versioning-specification-semver)

## 方法

运行前手工冻结 12 个问题、两版答案及必要的引用，合计 24 个评分项。同一问题跨版本重复用于修订对照。题型含直接查找、跨条款组合、适用范围、缺失事实、两版明确规则的变化。使用本机 Ollama 的 Qwen3 4B，经项目 `get_llm()` 调用。规范正文与问题是唯一任务数据。抽取不看题目及标准答案，问题结构化不看规范和标准答案。模型权重固定。

| 路径 | 具体操作 |
|---|---|
| 人工核对图 | 人工核对的资料断言与案例事实，用已有图运算求解 |
| 自动抽取图 | Qwen3 从资料识别 11 类断言，引用必须回到本版已编号条文，支持或否定须匹配连续原文，图再使用人工核对的案例输入 |
| 完整流程 | 在自动抽取图上再使用 Qwen3 解析自然语言问题和已知案例事实 |
| 直接阅读 | 同一个 Qwen3 直接读取同样的编号正文并回答同一组自然语言问题 |

图使用已有的四态证据合取计算，预定义关系目录和条件结构。资料导入决定某个断言在当前版是有支持、明确反对或没有足够证据。图计算返回状态、出处和缺项，CLI 可从已保存的任一版图处理新问题。支持从已发布的两个 HTML 页面提取编号章节，适用范围为本轮约定的 SemVer 问题目录。

答案正确和必要出处覆盖分别核对。出处覆盖检查编号是否合法及是否包含预标的必要条款。原文片段匹配属于写入校验，语义是否正确通过人工标注另行检查。公开资料可能已被模型预训练见过。两版中无明确依据的题按未知评分，版本切换测试检查系统是否依赖当前资料。

## 实测结果

| 路径 | 1.0.0 答对 | 2.0.0 答对 | 合计 |
|---|---:|---:|---:|
| 人工核对图 | 12/12 | 12/12 | 24/24 |
| 自动抽取图，案例条件经核对 | 12/12 | 12/12 | 24/24 |
| 完整流程，自动解析问题 | 5/12 | 4/12 | 9/24 |
| Qwen3 直接阅读 | 7/12 | 8/12 | 15/24 |

自动抽取的 22 个断言状态均与人工标注一致。需要出处的肯定断言均通过原文片段校验。案例条件经核对时，24 项图答案及预标的必要出处全部匹配。包括一条需要同时看新增功能与已发布版本不可变的题，2.0.0 的出处覆盖第 3、7 条。

自然语言入口的必要出处覆盖两版各 11/12，最终答案仅 9/24。模型多次漏掉已经明写的主版本，令本来能回答的问题变成未知。另有一道未说明是否已经发布的题，解析时把未知写成了否定。两个问题选错了要计算的目标。直接阅读 15/24，在当前自然语言链路上领先。另以中文调用一次入口，问题明确给出了 1.4.7 和向后兼容的新接口，图找到了相关条款，但解析仍漏掉主版本与新增功能，输出证据不足。这次中文测试单列。

确认问题目标和案例条件后，CLI 可直接在已保存的图上计算。同一个案例中，现有版本 2.4.3，仅把现有公开接口标弃用。1.0.0 对「必须升次版本并把补丁归零」给出资料未明确；2.0.0 给出明确要求并列出第 5、7 条。两次问答都复用了同一份经核对的结构化案例，换用资料版本后立即重算。现阶段可演示的是有出处的规则组合和修订，任意书籍构图和神经训练收益待验。

## 运行记录与复现

初次请求触发本机兼容接口超时。核对请求后发现客户端把 `max_tokens` 改名为 `max_completion_tokens`，本轮 Ollama 兼容接口需要明确传递前者。实验入口用 480 个输出 token 上限、流式完整 JSON 停止和固定种子。抽取结束后，保留两版图和输入哈希，对问题解析及直接阅读采用结构约束与小批请求续跑。问题、出处预标和评分规则在全部尝试中保持固定。 [本地接口参数说明](https://docs.ollama.com/api/openai-compatibility)

`document_reasoning.py run --source-dir /ABS/SOURCE --fixtures experiments/graph-cognition/document_reasoning_cases.json --output /ABS/NEW_RUN` 读取两份官方 HTML，分别命名为 `1.0.0.html` 与 `2.0.0.html`。实测在实验 Python 环境经 `PYTHONPATH=sidecar:sidecar/.venv/lib/python3.12/site-packages` 复用项目模型客户端，本机 Ollama 运行 `qwen3:4b`。部分阶段已保存时可用 `--resume` 续跑。已保存结果可用 `replay --archive /ABS/RUN --fixtures /ABS/CASES.json` 独立核对。

有确认过的案例时，执行 `document_reasoning.py ask --graph /ABS/graph-2.0.0.json --case /ABS/confirmed-case.json`。案例文件形如 `{"target":"deprecation_zero_patch","facts":{"major_positive":true,"deprecation":true}}`。返回该版出处、依赖关系、缺项和实际用于计算的案例输入。

24 个成绩离线重放一致。单测确认错位出处被拒绝、未知事实不被当成否定、换版结论可翻转。117 项既有图实验回归通过，版本校验通过，0.4.131 → 0.4.132。

[逐题结果](../../experiments/graph-cognition/artifacts/document-reasoning-v1/result.json) · [核对后的换版问答](../../experiments/graph-cognition/artifacts/document-reasoning-v1/confirmed-2.0.0.json) · [归档清单](../../experiments/graph-cognition/artifacts/document-reasoning-v1/manifest.json)
