# 语音机器人项目切换

日期：2026-11-09。版本：0.4.65 → 0.4.66。
状态：experimental；真实模型、麦克风及原生语音验收仍待执行，`feat-voice-project-selection.passes=false`。

## 交付行为

- 语音工具新增`switch_project(project_id)`：先`list_projects`核对项目ID，单独切换成功后再读写。未显式选择时兼容原Host当前应用项目。
- 选择属于当前语音会话，跨轮保持到再次切换或关闭；不改变主界面项目、聊天绑定或B/A任务。切换失败保留原选择和规则。
- Host新增令牌保护的项目范围只读端点，核验项目登记/未删除状态和绝对、存在的本地目录；sidecar继续拒绝过宽根，不接受模型传工作区根。
- 文件/目录/文档/项目语义检索以所选根与project_id执行，Shell cwd同步。新模型系统上下文装入目标项目规则；旧项目系统规则替换，文件回执带project_id。
- 复用查询范围版本，切换使旧文件查询取消、缓存不再公开，全局历史/时间查询保持。Host核验期间插话/关闭，晚到切换结果不得安装。
- 写入沿用现有三档审批；Shell审批前固定根、审批参数带cwd，执行前重新校验，不能把旧批准移到新项目。项目目录被移动/删除不静默改根；用户重新选择才能采用新根。
- Python仍是原来的非沙箱进程工具，其cwd不会随项目选择变化；文件操作需明确绝对路径或使用项目Shell。不改变它的权限模型或全局进程cwd。

## 验证

- 首轮定向回归：70 passed，包含新项目选择、真实文件worker、Shell、Python、ReAct、长轮次及原文件范围测试。
- 完整语音回归：`sidecar/.venv/bin/python -m pytest tests/test_voice*.py -q`（工作目录sidecar），386 passed；仅有既有Starlette测试客户端弃用提示。
- Rust：`cargo test --manifest-path src-tauri/Cargo.toml host_projects::tests -- --nocapture`，7 passed；覆盖已登记项目、未删除状态、无目录/相对目录/不可用目录/未知项目拒绝、规范化根和目录更新。
- 版本脚本18项单测、`pnpm --config.verify-deps-before-run=false version:check`及diff检查通过。
- TypeScript与Vite生产构建通过（原生包构建的beforeBuildCommand执行）；保留既有大分块/浏览器数据等构建警告，未改相关功能。
- `pnpm --config.verify-deps-before-run=false exec tauri build --debug --bundles app`通过，测试包`target/debug/bundle/macos/Trilobite.app`。debug源码模式重启后使用本仓sidecar；未自动重启用户应用。

新测试实际读取两个临时项目中的同名文件，实际Shell在选中项目写入并核对另一个项目没有文件；Host响应与模型用替身，语义检索适配用替身核对project_id/root传递。覆盖跨轮/主界面项目变化/独立语音会话、失败切换、原项目回执失效、同项目重试、在途查询清理、插话期间晚到Host响应、切换混合批拒绝、审批期间换项目不执行，以及通过原full档实际写入。

旧上下文工具测试曾硬编码禁止`switch_project`，按本次授权改为允许该入口，同时验证模型仍不能给文件读取或切换工具注入任意根/项目范围。未放开其他记忆写入、数据库或B派单工具。

## 原生验收步骤（待执行）

1. 完整加载本版本Host和sidecar；只刷新前端不能加载新增Host路由。
2. 说“查看项目A的README”，再说“切到项目B看同名文件”，核对项目与文件来源；名称有歧义应澄清，明确项目不要求手动去主界面绑定。
3. 在授权测试项目请求创建一个小文件/运行短测试，确认实际项目目录与结果；依现有审批档位处理需要审批的操作。
4. 手动浏览其他UI项目，再继续语音读取，语音选择应保持；关闭并重开语音不自动恢复旧选择或执行旧任务。
5. 切换/审批/读取过程中插话，核对旧范围操作不会换根、旧回执不会冒充新项目结果；项目无目录/删除/改目录应如实失败。

没有启动/停止用户应用、麦克风、真实模型任务或B目标；自动化不证明真实语音行为通过。
