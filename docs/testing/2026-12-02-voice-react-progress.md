# 语音 ReAct 无进展循环排查

状态：FIX implemented，版本 0.4.138 → 0.4.139。真实供应商、麦克风、原生窗口与整场演讲验收仍待完成，features.json 不变。

## 现场

用户反馈“打开文件执行很久没有打开，一直循环”。只读核对开发数据根的语音账本及 `logs/sidecar/trilobite.jsonl`：

| 请求 | Asia/Shanghai 时间 | 模型轮数 | 实际查询任务 |
| --- | --- | ---: | --- |
| `5b3181d3-ecfb-46d7-b3bd-02696413fa83` | 21:28:52 开始，21:31:47 被插话取消 | 40（round 0–39） | search_files 21 次、read_pptx 7 次且全部 failed、get_app_state 1 次；没有打开文件任务 |
| `31a428ff-aab6-4905-bfc2-61540813034f` | 21:32:37 开始，21:33:47 被取消 | 17（round 0–16） | list_dir 2 次、list_projects 1 次、read_pptx 5 次返回 succeeded、get_app_state 3 次；没有打开文件任务 |

第二条请求的模型随后声称“成功但没有内容”，现有摘要不足以证明工具正文确实为空，不把模型自述当成原始证据。期间还存在 Try Byte/Trailblaze/Trilobite 的转写和项目纠正，不能把每次用户插话都归为执行循环缺陷。

语音账本里 `5e0896f6-4d66-43ad-ba25-0ff0b148d57d` 明确记录：

- 已读 `output/trilobite-launch-deck.pptx`。
- 连续加载 app 包，均返回 skipped_tools 含 `open_workspace_file`、`open_target` 等。
- 中间重新加载 files、列同一目录、读取 app state，仍无法装载打开文件工具。

截图中的 20:59 旧记录另有错误显示：document_control 的外层异步任务 running 被画成“已完成”，随后真正的 UI 导航确认失败。上一修复解决 PPTX 渲染控制和失败播报，本次继续修其上层工具调度与回执状态。

## 根因

1. 工具上限 28，常驻 11，files/app 各 10，加起来 31。原 `_attach` 只追加、不释放；先装 files 后装 app，部分 app 工具就永久缺席。重复 load_tool_pack 不会增加容量。包使用 set 迭代，还让缺席项依赖进程迭代顺序。满额时 `read_voice_tool_context` 也可能进不了 schema，进一步妨碍回读。
2. 循环允许正常长任务无限继续，但没有针对“相同操作、相同结果、没有实际推进”的检测。模型因此反复检索/读取失败，直到用户打断。
3. `tool_trace_entry` 只看顶层 ok/error：任务的 status=failed/error_code，或 worker succeeded 但内层 app receipt rejected，都会被误报成功。首次快速等待返回 running 后，自动等待拿到终态也没更新原工具卡。

## 修复

- 显式请求工具包时，保留常驻工具、当前讲解/回读工具及请求包，卸载较早的其它领域工具腾出空间。确定性排序，仍维持 28 上限；回执列出真实 tools 与 unloaded_tools。工具仍在下一次模型绑定后可调用，授权路径不变。
- 对文件观察、工具包加载和失败操作比较参数、范围版本及结果；忽略任务编号和观测时间这类每次必变的字段。同一步骤同一结果累计三次即停止本轮重复，跳过本批后续预生成动作并说明未推进。异步任务在真正取得终态后计数。实际导航、项目切换、执行或完成播报会清空重复计数；新结果与正常长演讲不受固定步数限制。
- 统一读取外层任务状态及内层操作回执：running/accepted 保持等待，failed/error_code 和 rejected 显示失败。自动等待、讲解前导航确认取得终态时，回填原工具卡状态；400 字符摘要优先展示实际结果与错误。
- 历史面板数据适配保留 running/failed/succeeded，不再把新记录的等待状态画成已完成。没有重写旧历史账本，旧的错误成功标记不能据此作为完成证据。

## 验证与边界

新增回归覆盖满额换包后完整 app 工具可见、回读工具仍可调用、必须下一轮才能执行新工具、同步/异步相同查询停止、新内容继续、外层失败/内层拒绝/accepted 的状态区别及历史面板等待/失败显示。既有长循环与逐页语音测试用于检查没有误加固定步数截断。

```sh
sidecar/.venv/bin/python -m pytest sidecar/tests/test_voice*.py -q
pnpm --dir ui exec vitest run src/components/companion/CompanionVoiceHistory.test.tsx
pnpm --dir ui exec tsc --noEmit
pnpm version:check
pnpm --dir ui build
```

完整语音回归 579 passed（109.39 秒），定向后端 29 passed，历史面板 7 passed，TypeScript、版本校验及生产构建通过。测试有既有 Starlette/React act 警告，构建有既有资源体积等提示。

此验证覆盖实际 ReAct、装载器、任务管理器与工具回执；模型规划、Host 和慢文件查询使用受控替身。未宣称真实模型、麦克风、Tauri 文档窗口与扬声器已完成组合验收。新的 Python 调度逻辑需要完整重启应用/sidecar 后加载，仅重开 PPT 不生效。
