# SNN 自主工具决策：真实文件与聊天链路接入

- 日期：2026-10-18
- 状态：**implemented / experimental**。已在当前源码开发版启用并重启，真实聊天接口验证 SNN 先读取 README；后续大模型分析因 OpenCode Key 过期失败，完整回答验收仍未完成。
- 用户本轮要求：接话延后，先接自主工具决策，跑通简单场景。接话与事实问答均未实施。

## 实际接入

在 `research_agent` 工具白名单过滤后、首次模型请求之前，增加可选 SNN 取证阶段。Rust `act` worker 返回候选 id；Python 侧仅执行已提供的 `list_dir`、`search_files`、`read_file`，走原有父级权限检查和文件工具。SNN 不能指定任意工具、shell、写入或外部副作用，也不改变任务授权。

只对已绑定项目、用户来源、非浏览器专用会话启用。候选路径限定本轮工作区，排除路径逃逸和符号链接越界；搜索按 ASCII 符号词边界生成候选，命中结果生成读文件候选，相邻重复读区间合并。候选生成与路径检查是确定性边界；选哪个工具、哪条查询/文件候选和何时让渡由 SNN 选择。

每轮最多6次只读工具，累计正文64KiB、单项约16KB，策略响应超时3秒、单次工具超时10秒。模型缺失/校验失败/非法候选/预算耗尽回到原有 Agent；取消会杀死并回收 Rust worker。Rust和Python路径均显式配置，不依赖当前工作目录。

工具 start/end 事件复用现有 SSE 工具卡并标记 `source=snn`。真实调用和结果记录在现有执行账本，转换为配对 AIMessage(tool_calls)/ToolMessage 进入后续模型上下文，未增加第二套产品事件数据库。`ready` 仅是策略决定结束准备，并非已经证明证据充分；分析 Agent 仍可补充工具。

## 模型与训练

- 复用64神经元、256维输入的 Rust 策略，输入/循环/输出均可训练。
- 新适配器 `snn-prefetch-v3` 使用本地中文字符一/二元组与 ASCII 词，去重后每段最多64词，避免长正文使发放饱和。原始证据另外交给分析模型，不由词法编码替代。
- 52条明确标注的临时文件轨迹，重复8轮（416条训练输入），教师是**夹具指令，不是LLM**。包括6种文件/符号、四种中文请求措辞、等待/不操作，以及定义、import和调用等多个搜索命中。真实 `read_file`/`search_files` 生成观察。
- 编码改变后新建实验模型，没有将10月9日旧模型直接当作适配模型。不宣称本轮证明了跨任务持续学习、不遗忘或中文语义泛化。
- 模型 manifest 包含适配器版本与权重SHA-256，聊天加载校验。未自动训练、晋升或覆盖在线模型；新示范增量学习仍可经已有 train worker 离线执行。

## 限定场景结果

对当前真实 Trilobite 仓库执行，无模型服务参与取证：

| 输入 | 实际轨迹 | 结果 |
|---|---|---|
| 先读取 README.md | read_file README.md → ready | 1次调用，取得前80行及内容哈希；并非读完120行全文 |
| 检查 resolve_in_root | search_files → read_file advanced.py 两处 → read_file core/path_boundary.py → ready | 4次调用，最终取得定义所在文件；多读了两处引用，选源效率待改进 |
| 先别读取项目 | defer | 0次调用 |

这些场景用于开发调试，不能视作冻结盲测或总体准确率。早期模型在长README上耗尽6步预算，单命中训练也不足以应对多命中源码；加入特征限幅、长中文资料和多命中训练后得到上表轨迹。保留这些限制，不把接入成功等同于肌肉记忆验收完成。

另对相同观察/候选做首步冷启动对照：未训练模型对上述三个输入均选 defer；训练后分别选 read_file、search_files、defer。候选与执行器不变，仅权重变化；这支持“首步选择确由学习改变”，不代表完整任务泛化或长期持续学习已通过。见 `tool-integration-v3-cold-control.json`。

初始总结见 [真实工具摘要](../../experiments/snn-evidence/artifacts/tool-integration-v3-summary.json)。训练模型与完整真实轨迹已压缩归档于 `experiments/snn-evidence/artifacts/tool-policy-v3.json.gz`、`tool-integration-v3-traces.json.gz`；manifest 为 `tool-policy-v3.prefetch.json`。

## 验证范围

- SNN相关7项 Python 测试通过：长中文特征限幅、路径/能力边界、真实命中候选、失效回退、取消回收、Rust进程+实际文件工具，以及完整 `run_chat` 的首次模型请求已含真实文件正文/哈希。
- 加上并发、模型池与权限回归共86项通过。Rust现有7项测试通过，严格 Clippy 无警告。
- 聊天测试用**真实 Rust worker + 真实文件工具 + 替身分析模型**；未使用真实云端模型，不代表桌面窗口实测或真实模型分析质量已经通过。默认关闭的旧路径回归通过。

## 本机启用与复现

已准备本机源码开发产物，位于 `/Users/wuguirong/sourceCode/trilobite/.build/snn-prefetch/`：`act`、`policy.json`、`policy.prefetch.json`、`enable.env`。`.build` 不入 Git；持久真相源为代码、压缩模型、manifest和验证摘要。当前实例已用下节的源码配置文件启用并重启，环境变量方式仍可用于其他源码实例。

在启动源码开发版的终端加载：

```sh
source /Users/wuguirong/sourceCode/trilobite/.build/snn-prefetch/enable.env
```

随后按原有开发入口启动/重启 sidecar，使其继承 `TLB_SNN_ENABLED=true`、`TLB_SNN_WORKER`、`TLB_SNN_CHECKPOINT`。仅刷新前端不会加载新的 Python 代码或环境；关闭使用 `TLB_SNN_ENABLED=false` 后重启。尚未加入桌面设置UI，也未打入发布包。

> **注（2026-10-20，commit 5c7c248）**：本文是历史验证记录。`TLB_SNN_ENABLED` 开关、
> 自主取证链路与 `run_local.py` 均已随「拆除 SNN 自主工具执行」一并移除，按上文命令启动
> 不会再触发任何工具执行。现存环境变量只有 `TLB_SNN_WORKER` / `TLB_SNN_CHECKPOINT`，
> 它们仅决定基座能否加载，不驱动执行。

独立运行同一适配器，无需启用应用开关或模型API：

```sh
rtk proxy sidecar/.venv/bin/python experiments/snn-evidence/run_local.py --workspace /Users/wuguirong/sourceCode/trilobite --worker /Users/wuguirong/sourceCode/trilobite/.build/snn-prefetch/act --checkpoint /Users/wuguirong/sourceCode/trilobite/.build/snn-prefetch/policy.json --task '先读取 README.md'
```

从源码重训（输出目录须为全新绝对路径，init拒绝覆盖模型）：

```sh
rtk proxy cargo build --release --bins --manifest-path experiments/snn-evidence/Cargo.toml --target-dir /tmp/trilobite-snn-tools-target --locked --offline
rtk proxy sidecar/.venv/bin/python experiments/snn-evidence/train_local.py --binaries /tmp/trilobite-snn-tools-target/release --output /tmp/trilobite-snn-new-tool-model
```

定向集成回归（显式配置时不跳过真实worker检查）：

```sh
rtk proxy env SNN_TEST_WORKER=/Users/wuguirong/sourceCode/trilobite/.build/snn-prefetch/act SNN_TEST_CHECKPOINT=/Users/wuguirong/sourceCode/trilobite/.build/snn-prefetch/policy.json sidecar/.venv/bin/python -m pytest sidecar/tests/test_snn_prefetch.py -q
```

## 后续

当前实例已重启；待有效模型配置与必要的出站授权后，继续真实分析完成和工具卡验证，再推进错误状态纠正、降低多余读取、未见中文请求/目录结构、反馈学习与旧技能保持。联网尚未接入。原整体目标继续 active，features/Sprint不改为已完成。

## 实际启用验证（用户确认后）

为使已经运行的桌面父进程重启后也能启用，增加源码模式的本地配置入口：

`<TLB_SOURCE_ROOT>/.build/snn-prefetch/runtime.json`

本机已保存 `enabled=true` 和绝对 worker/checkpoint 路径。仅源码模式读取，发布模式不自动读取；显式 `TLB_SNN_ENABLED=false` 优先关闭。配置缺失、损坏、超长或含相对路径时忽略。读取在后台线程进行，正常聊天不增加外部服务请求。

> **注（2026-10-20，commit 5c7c248）**：`TLB_SNN_ENABLED` 开关已于本次「拆除 SNN 自主工具执行」
> 中移除，本节所述「显式置 false 关闭」的方式不再存在，`runtime.json` 的 `enabled` 只表示基座
> 可见/可加载。现存环境变量只有 `TLB_SNN_WORKER` / `TLB_SNN_CHECKPOINT`，它们同样只决定
> 基座能否加载，不驱动任何执行。

`/health` 现在返回 `snn_prefetch` 的 enabled/ready/adapter 布尔状态与版本，不返回凭据或机器路径。ready核查执行程序存在且可执行、适配器版本和模型SHA-256；行为是否正确仍须按工具轨迹验证。

重启前 `/chat/runs` 活动数为0。使用原命令 `pnpm tauri dev --no-watch --config src-tauri/tauri.no-watch.conf.json` 重启开发版。新 host PID 34086、新 sidecar PID 34580，健康检查实际返回：

```json
{"status":"ok","snn_prefetch":{"enabled":true,"ready":true,"adapter":"snn-prefetch-v3"}}
```

通过已有、权威绑定到本仓库的测试会话，向真实 `/chat/runs` 提交“先读取 README.md”，工具白名单只含read_file/search_files/list_dir，未提交保存对话正文或修改模型配置的请求。

- run id：`342e6341-1ae4-46e7-a96d-0e7d21658267`。
- 实际事件顺序：SNN `tool_start read_file` → 带正文/哈希的 `tool_end` → `snn_prefetch ready, steps=1, llm_calls=0` → 模型请求 `context_usage tool_selection` → OpenCode返回401，`api_key_expired`。
- 这证明**当前运行应用已经使用SNN取证**，不只是离线测试或配置文件存在。它不证明真实LLM最终分析成功，也未核对桌面工具卡的视觉呈现。
- 尝试用项目已有custom模型配置继续验证时，自动审批拒绝了该工具动作：可能将README发送到未获明确数据目的地授权的外部服务。该请求未发出。已核对目的地为用户配置的 `https://api.teamorouter.cn`、模型 `claude-sonnet-5`；需用户授权上述数据与目的地后才能继续，未改Key或全局模型配置。
- 新增源码配置/显式关闭/发布模式隔离回归，SNN相关8项、合并定向87项通过。原Rust7项结果仍适用（本轮未改Rust）。

摘要证据：[在线启用记录](../../experiments/snn-evidence/artifacts/tool-live-activation-2026-10-18.json)。原始SSE保存在本机 `.build/snn-prefetch/live-acceptance.json`，正式run账本保留对应事件。

用户现在可在绑定项目的普通聊天中做场景测试；后续分析需使用有效的模型配置。联网、接话、自动在线学习和不遗忘验收仍未完成，整体目标保持active。
