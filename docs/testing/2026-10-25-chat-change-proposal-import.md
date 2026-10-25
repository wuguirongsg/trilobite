# 主对话 ChangeProposal 导入失败排查

状态：VERIFY；原因已复现，运行实例重启后的原生对话待复测。未改运行代码、用户数据或 feature 状态。

## 证据

- 用户截图 15:18：`cannot import name 'ChangeProposal' from 'tlb_agent.core.companion_goal_decisions'`。
- 当前源码宿主 PID 63010 于 2026-10-25 15:01:52 启动；sidecar PID 64273 于 15:02:27 启动（Asia/Shanghai）。
- 提交 `e265b90` 于 15:15:34 新增 `ChangeProposal`，并使 `tools/goal_work.py` 在模块顶层导入它。
- `research_agent.py` 的常规、tiny 和 light 工具构建都会延迟导入 `build_goal_work_tools`，所以主对话也会触发这一伙伴工具模块的导入。
- 在独立测试进程中将父提交的 `companion_goal_decisions.py` 加载进 `sys.modules`，再导入当前 `goal_work.py`，精确复现相同 ImportError；旧缓存中没有 `ChangeProposal`。
- 全新 `.venv` Python 进程导入当前 `ChangeProposal` 和 `goal_work` 成功；`test_companion_concrete_proposals.py` 为 4 passed。

## 结论与恢复

时间线及精确复现表明，运行进程缓存旧 core 模块、随后延迟加载新 tools 模块会形成混合版本。无需补造类型或修改模型配置；应重启 Python sidecar，或完全退出并重新启动当前 Trilobite 开发实例，再重发失败消息。只刷新前端不会清空 Python 模块缓存。

本次没有强行终止运行实例，未验证重启后的真实模型回复。后端源码更新涉及已加载模块及新导入符号时，应以完整 sidecar 重启验证；新进程单测不能证明长驻旧进程已更新。
