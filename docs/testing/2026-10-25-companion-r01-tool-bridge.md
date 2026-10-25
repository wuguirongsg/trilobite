# R01：无项目 A 的实际工具门对齐

日期：2026-10-25。状态：implemented（作用域与跨语言自动化验收）；原生真实模型短测继续归R11。

## 问题与最小修复

Python 允许无项目研究任务，SQLite将其项目存为NULL，run工作区使用`default`数据桶。Rust目标工具门原先使用`t.project_id=?`比较，无法匹配NULL，导致A能进入运行槽却在首次普通工具前被拒绝。

在现有`companion_policy::assess`中将可信任务的NULL映射为既有`default`桶，并同时核对：

- 任务关联的目标、阶段、节点和任务正在运行；
- 当前run传入的工作区项目桶；
- 工具实际请求资源的项目（可规范化`project:`前缀）。

三者必须匹配；无项目并不是任意项目授权。不新增模型可选的授权字段，也不绕过原文件根、路径、策略、停止或固定边界。B的全局项目发现和切换路径不变，A不能通过参数切到其他项目。

## 验证

1. Rust策略与伙伴相关测试：**17 passed，1 ignored**。新增无项目常规工具放行；运行桶/参数项目/节点/目标/阶段伪造拒绝，暂停/完成/等待B的任务拒绝；绑定项目正常，文件根缺失和路径越界拒绝，全局停止和策略变更拒绝。
2. Python伙伴、工作区与准入回归：**210 passed，6 skipped**。6项跨语言测试默认显式跳过，需下面命令启用；一条既有Starlette/httpx弃用提示。
3. 显式Python→Rust联动：**6 passed**。Python真实目标/任务表、GoalExecution/run工作区及research_agent嵌套工具调用入口形成载荷；Rust按真实Python表结构反序列化并执行生产`reserve/assess`，允许后执行实际LangChain `calculator`得到4，并核对持久动作关联与工具额度。覆盖有/无项目成功、错误节点/工作区项目/工具参数项目拒绝，以及停止/目标修订后不进Host/工具。
4. Host开发构建：`rtk cargo build --manifest-path src-tauri/Cargo.toml`通过，0 errors；11条既有警告。没有运行或重启用户应用。

```sh
rtk proxy env PYTHONPATH=sidecar TLB_TEST_COMPANION_RUST_BRIDGE=1 sidecar/.venv/bin/python -m pytest -q sidecar/tests/test_companion_host_tool_bridge.py
rtk proxy env PYTHONPATH=sidecar sidecar/.venv/bin/python -m pytest -q sidecar/tests/test_companion*.py sidecar/tests/test_run_workspace_context.py sidecar/tests/test_chat_admission.py
rtk cargo test --manifest-path src-tauri/Cargo.toml companion -- --nocapture
```

联动通过测试专用、默认ignored的Rust函数交换临时JSON文件，替代HTTP传输；策略判断、Python工具上下文、实际工具和SQLite模式不使用返回allow的替身。finish投递为测试替身，不代表原生HTTP鉴权、动作结算/取消或真实模型端到端已验收。测试代码不编入生产工具/API；普通Rust测试不依赖Python。

## 用户短测与后续

重新构建并重启Host后，在不选择代码项目的研究目标中让B委派A执行一次公开资料研究。确认A工具不再因`goal_task_scope_inactive`被误拦、结果回到所属目标；需要项目文件的任务仍应走对应项目作用域。此测试不代表任意资料源已经可访问。

R02起继续收口C01–C04消息并发/续跑与B按需查询A状态；当前没有把原C项或I02完整隔离验收标为完成。R01也没有开放自身源码修改、技能安装晋升或后台常驻。
