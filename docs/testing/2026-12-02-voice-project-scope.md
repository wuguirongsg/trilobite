# 语音项目选择与目录读取失败

状态：FIX implemented，0.4.139 → 0.4.140。项目/只读工具免额外授权；具体危险命令与代码沿用现有统一审核。真实模型、麦克风、原生窗口整场演讲仍待验收，features.json 不变。

## 真实回执

开发语音账本 `~/.trilobite-dev/memory/events-v1/voice-turns.jsonl` 中，2026-12-02 21:53:55（Asia/Shanghai）请求 `6274a743-3264-491b-a682-330e37a38e5b`，用户原话“在Trilobite项目里”：

- `switch_project(project_id=e751948de788ab6a)` 返回 `switch_not_requested`，说明是工具内的额外关键词门槛拒绝，并非统一智能体审核拒绝。
- 目录读取外层回执明确 `project_id=96828fbc00ac5785`，即“公司资料”，未切到 Trilobite。
- `list_dir("")` 成功，实际根为 `/Users/wuguirong/公司资料`；`list_dir("output")` 三次返回 `query_failed`，最后触发上一修复的 no_progress 停止。
- 同轮共 4 次 switch_project、4 次 list_dir、2 次 list_projects、1 次 load_tool_pack。最后的重复检测按预期止住了循环，但没有解决此前的项目切换拒绝。

## 根因与用户决定

当时工作区的 `read_tools.py` 额外实现了 `project_switch_requested`：项目名之外还要出现固定动作词（切换、切到等）。用户明确指定项目的自然说法“在Trilobite项目里”被误拒，后续继续查旧项目。该判断不属于 `_authorize → approval_rules → approval.decide` 统一链路。

用户明确要求：切换已登记项目、列目录、读取文件无需另设授权；具体危险命令/代码由现有智能体审核机制处理。本轮直接移除额外判断及其提示词，不把它替换成更长的关键词表或新的确认步骤。已登记项目、合法路径、Host 范围、旧结果失效与审批期间范围复核等有效性检查继续保留。

另一个诊断缺口：系统把 FileNotFoundError 等 OSError 全收敛为 query_failed，模型无法区分目录不存在、不是目录和权限不足。本机核对 `/Users/wuguirong/公司资料/output` 不存在，Trilobite 的 output 存在。

## 改动

- 移除 `project_switch_requested`、动作词常量、`_last_user_text` 和 switch_not_requested 分支。更新工具说明，按任务选择登记项目，无额外授权口令。
- 保持切换工具单独调用、成功后使用回执 workspace_root；失败不得把旧项目查询冒充目标项目结果。没有新增审批层。
- query_worker 按固定公开错误码返回 path_not_found / not_a_directory / permission_denied，不回显系统异常正文或私人路径。
- 保留工作区原有文档等待窗口修补：文档解析最多快速等待 10 秒，未结束返回明确 running 与查询编号。没有改变审批、任务取消或范围校验。

## 验证

定向回归 50 passed：

```sh
sidecar/.venv/bin/python -m pytest sidecar/tests/test_voice_project_selection.py sidecar/tests/test_voice_read_tools.py sidecar/tests/test_voice_auth_bridge.py -q
```

新增用例以真实文件子进程验证“在Trilobite项目里”、仅项目名、中文任务与英文说法均可选择登记项目并读取所选项目 output；Host 项目元数据使用受控替身。读取/项目导航不调用审核器；危险 rm 命令和启动子进程的 Python 代码仍调用现有审核，并服从拒绝。实际文件缺失、文件被当作目录返回明确错误，原路径/链接边界回归保留。

本机实际 worker 探针（未替换解析器或文件 I/O）：

| 操作 | 实际结果 |
| --- | --- |
| 公司资料根下 list_dir(output) | ok=false，path_not_found |
| Trilobite 根下 list_dir(output) | ok=true，实际 path 为本仓 output，含 playwright/ 与 trilobite-launch-deck.pptx |
| Trilobite 根下 read_pptx(output/trilobite-launch-deck.pptx, limit=800) | ok=true，total_chars=1507，返回 800 字符正文 |

完整语音回归 586 passed（113.99 秒），版本校验与生产构建通过。仅验证解析、范围与审核分流，不将其等同真实模型选择工具或麦克风/原生演讲通过。Python 进程需完整重启后加载此修复。
