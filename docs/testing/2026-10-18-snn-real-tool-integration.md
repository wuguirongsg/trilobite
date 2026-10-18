# SNN 自主工具决策：真实文件与聊天链路接入

- 日期：2026-10-18
- 状态：**implemented / experimental**，源码接入与限定场景已验证；桌面实机和真实模型最终分析尚未验收。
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

已准备本机源码开发产物，位于 `/Users/wuguirong/sourceCode/trilobite/.build/snn-prefetch/`：`act`、`policy.json`、`policy.prefetch.json`、`enable.env`。`.build` 不入 Git；持久真相源为代码、压缩模型、manifest和验证摘要。当前运行的桌面 sidecar **未重启，未改变其环境**。

在启动源码开发版的终端加载：

```sh
source /Users/wuguirong/sourceCode/trilobite/.build/snn-prefetch/enable.env
```

随后按原有开发入口启动/重启 sidecar，使其继承 `TLB_SNN_ENABLED=true`、`TLB_SNN_WORKER`、`TLB_SNN_CHECKPOINT`。仅刷新前端不会加载新的 Python 代码或环境；关闭使用 `TLB_SNN_ENABLED=false` 后重启。尚未加入桌面设置UI，也未打入发布包。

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

桌面重启后验证工具卡和真实分析模型收到证据，之后继续错误状态纠正、降低多余读取、未见中文请求/目录结构、反馈学习与旧技能保持。联网尚未接入。原整体目标继续 active，features/Sprint不改为已完成。
