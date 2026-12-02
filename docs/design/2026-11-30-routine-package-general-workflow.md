# 通用流程包（Routine Package）设计与落地规范

状态：Proposed / DESIGN。**未授权开发，本文不改变任何 features.json 状态，也不含已实施代码。**
范围：把"重复性流程"沉淀为可复用的固定程序；以发货单整理为第一个真实实例。
命名：新概念叫 **routine / 流程包**。`workflow` 一词已被 `browser_workflow`（会话跨轮检查点）占用，概念不同，不复用该名字。

---

## 0. 一句话

通用化的对象不是"一个万能脚本"，而是**一份目录契约**：机制只有一套（发现 → 解析 → 执行 → 校验 → 回报 → 升级），每个具体流程只是这套壳里的一个包；正常批次零模型参与，只有"变化点"才升级。

---

## 1. 目标与非目标

### 目标

1. 重复流程从"每次对话逐行推理"降为"一条命令 + 一份结构化回执"。
2. 同一套壳覆盖多类场景：数据整理（发货单）、数据统计、浏览器自动化、代码审查、磁盘清理。
3. 环境变化（列名、字段结构、枚举值）不会静默写坏数据；变化被**局部化**成可审计的未知项。
4. 不可逆副作用（下单、付款、删文件）由机制拦截，而不是靠脚本自觉。
5. 为 Jev 式"有限候选选择"预留接口，且默认不产生额外模型调用。

### 非目标

- 不做带界面的应用（那是 `2026-10-13-app-platform-architecture.md` 的路线，仍停在设计稿）。
- 不在 M1–M3 引入 TypeSafe / d3 作为默认依赖（第三方传输 + 本机无法承载 26B）。
- 不把 `shell_exec` 之外的执行通道引入为必需项（避免平台回归面扩大）。
- 不在本轮写"通用 runner 框架"（见 §2 判据）。

---

## 2. 设计判据（为什么长这样）

| 判据 | 落点 |
|---|---|
| 策略与机制分离 | 机制固定（目录约定 + 校验 + 回报 + 升级）；策略全在 `routine.yml` / `rules.yml` 里，是数据不是代码分支 |
| 表示重于逻辑 | "位置即作用域"：包放在哪个目录，就只服务那个作用域，不靠配置声明权限 |
| 让问题局部化 | 一个包坏掉只影响它自己；内核 `run.py` 互不 import |
| 合适的大小 | 契约现在定（成本极低），通用 runner 等第二个真实流程出现再抽 |
| 最小惊讶 | 不复用 `workflow` 这个名字；不新增与 `shell_exec` 并行的执行通道 |
| 复核性优先 | 每个包必须带 golden 样本，否则"跑通了"没有证据 |

**为什么现在不写通用 runner**：五类场景目前只有发货单是真的跑过，其余是纸面推演。先抽象再实现等于猜共同点。契约（目录 + 字段 + 校验语义）可以现在就冻结，因为它不依赖具体流程；runner 的公共逻辑等 M3 用第二个真实流程验证后再抽。

---

## 3. 目录契约

### 3.1 作用域与解析顺序

两层，直接复用 `skills_loader.py` 已验证的双层模式（`_builtin_skills_dir()` + `_vault_skills_dir()`）：

| 作用域 | 物理位置 | 适用 |
|---|---|---|
| 项目级 | `<项目工作区>/routines/<routine-id>/` | 跟业务数据绑定：发货单整理、公司资料统计 |
| 平台级 | `<数据根>/routines/<routine-id>/` | 跟项目无关：磁盘清理、代码审查、通用统计 |

解析顺序：**项目级优先，平台级兜底**；同名时项目级覆盖平台级，并在回执里说明命中的是哪一层（避免"我改了没生效"的困惑）。

已核实的环境值：
- 数据根 = `/Users/wuguirong/.trilobite-dev`
- 公司资料：project_id = `96828fbc00ac5785`，工作区 = `/Users/wuguirong/公司资料`
- `shell_exec` 的工作目录就是项目工作区根，因此项目级包的相对路径 `routines/<id>/run.py` 可直接执行。

### 3.2 包结构

```
routines/<routine-id>/
├── routine.yml      # 声明式清单：唯一的"策略"入口
├── run.py           # 确定性内核：唯一的"执行"入口
├── rules.yml        # 领域规则表：唯一的"知识"入口，只允许追加
├── samples/         # golden 样本：唯一的"验收"入口
│   ├── case-01/{input/,expect/}
│   └── case-bad-missing-column/{input/,expect_error.txt}
├── NOTES.md         # 给人看的：例外、人工兜底、已知限制
└── out/             # 运行产物（gitignore）：unknown.json / RUN_RESULT / decisions.jsonl
```

固定五个文件，不多不少。新增能力只能进这五个位置，否则说明抽象错了。

### 3.3 `routine.yml` 字段表

必填：

| 字段 | 类型 | 职责 | 约束 |
|---|---|---|---|
| `schema_version` | int | 契约版本 | 当前 `1`；不匹配直接拒绝执行 |
| `id` | str | 唯一标识 | 小写短横线，必须等于目录名 |
| `title` | str | 人读名 | ≤40 字 |
| `status` | enum | `experimental` / `stable` | 只有 golden 全绿才能置 `stable` |
| `scope` | enum | `project` / `global` | 必须与所在层一致，不一致即拒 |
| `trigger.keywords` | list[str] | 发现用的触发词 | 3–8 个，进"流程目录"注入 |
| `trigger.description` | str | 一行用法 | ≤60 字，进"流程目录"注入 |
| `side_effect` | enum | `L0`/`L1`/`L2`/`L3` | 决定授权闸门，见 §4.5 |
| `interpreter.prefer` | list[str] | 解释器探测顺序 | 绝对路径，按序探测 |
| `interpreter.require_modules` | list[str] | 必需模块 | 探测失败即报错，不降级 |
| `inputs` | list | 输入来源 | 每项含 `name/kind/pattern/required/pick` |
| `outputs` | list | 产出位置 | `path_template` 支持 `{ts}` |
| `steps` | list | 有序步骤 | 每步 `kind: run\|check\|decision` |
| `validation` | dict | 契约校验规则 | 见 §6.1 |
| `on_unknown` | dict | 未知项策略 | `strategy: collect_and_report\|abort` |

选填：

| 字段 | 职责 |
|---|---|
| `decision_points` | 分支判定点声明，见 §5 |
| `budget` | `max_runtime_s` / `max_new_rows`，超限即中止 |
| `provenance` | 由哪次会话/轨迹沉淀而来，便于追溯 |

`steps[].kind` 的语义边界：
- `run`：纯变换，无判断。
- `check`：只读校验，失败即停，不产生写入。
- `decision`：必须声明 `point`，候选由程序生成（§5.2）。

### 3.4 `run.py` 契约

职责：**只做确定性变换**。不联网、不调用模型（决策点通过回调接口，见 §5）。

- 单一入口：`main(argv) -> int`。
- 必须实现三个开关：
  - `--check`：只跑契约校验，不写入。
  - `--dry-run`：跑完整流程，产物写到 `out/`，不碰真实目标。
  - `--from-unknown`：读取 `out/unknown.json`，只重算受影响的行。
- 退出码是**机制的一部分**，不可自定义：

| 码 | 含义 | Agent 应对 |
|---|---|---|
| 0 | 成功 | 读回执汇报 |
| 1 | 未预期错误 | 报错，不重试超过 1 次 |
| 2 | 契约不符（缺列/复合字段缺键/表头指纹变化） | 停下来问人，**不得自动修复** |
| 3 | 有未知项待处理 | 读 `unknown.json`，走升级流程 |
| 4 | 副作用被闸门拒绝（锁文件、L3 未授权） | 报给用户，等待 |

- 最后一行 stdout 必须是单行 JSON，前缀 `RUN_RESULT:`，内容固定为：
  `{ok, code, routine, version, counts{read,new,deduped,written}, artifacts[], warnings[], unknown_count}`。
- 只允许依赖：标准库 + `interpreter.require_modules` 白名单。**禁止 pandas**（会丢合并单元格，且不在 sidecar venv 内）。

### 3.5 `rules.yml`

职责：领域知识，纯数据，不含逻辑。

```yaml
version: 3
rules:
  - id: color-alias
    kind: mapping          # mapping | enum | threshold | whitelist
    map: {荧光绿: 浅绿色}
    source: history        # history | manual | escalation
    confirmed_at: 2026-10-16
```

约束：
- **只允许追加**，禁止脚本自动删除或改写既有规则（删规则必须人来做）。
- 每条规则带 `source`，`escalation` 表示来自例外升级，便于回溯"这条是谁加的"。
- 规则与 `run.py` 分离，改规则不需要改代码，也不需要重启任何东西。

### 3.6 `samples/`

职责：唯一能让"跑对了"变成可核对证据的东西。

- 每个 case 含 `input/`（原始输入副本）与 `expect/`（期望产物）。
- 比对方式：`run.py --dry-run` 后逐产物比对；表格类按"单元格值 + 合并区"比对，不按文件字节。
- 至少覆盖：**2 个真实历史批次** + **1 个反例**（缺列 → 期望 `exit 2`）。
- `status: stable` 的前置条件：全部 case 绿。

### 3.7 `NOTES.md`

给人看的：例外怎么处理、哪些情况必须找人工、已知限制。**不参与执行**，也不注入上下文（避免 token 浪费）。

---

## 4. 智能体如何发现、加载、运行

### 4.1 发现：注入"流程目录"

现状问题（上一轮已确认）：技能是**按需注入**的，Agent 可能不知道有这支脚本。

做法：把两层 `routines/*/routine.yml` 的四个字段拼成一段轻量目录，注入系统提示，与"技能目录"并列：

```
## 可用流程（routines）
- shipment-sheet-sync | 订单包裹导出 → 发货单插入 | 副作用 L1 | 触发：发货单/订单包裹/采购清单
- disk-cleanup        | 扫描并清理临时与大文件      | 副作用 L3 | 触发：磁盘清理/空间不足
```

预算：每个流程 ≤ 1 行，整体 ≤ 300 token。**只注入元数据，不注入正文**；命中后再读 `routine.yml`。

### 4.2 加载：读清单再决定

Agent 命中触发词后：
1. `read_file routines/<id>/routine.yml`
2. 依据 `inputs` 确认参数（必要时问用户"用最新导出文件吗"）
3. 依据 `side_effect` 走 §4.5 的闸门
4. 组装命令

### 4.3 运行：解释器探测是硬要求

已核实的坑：PATH 里的 `/opt/homebrew/bin/python3` **没有 openpyxl**；`/opt/anaconda3/bin/python3` 有 openpyxl 3.1.5；sidecar venv 有 openpyxl 3.1.5 但**没有 pandas**。

因此 `routine.yml` 必须声明 `interpreter.prefer` 探测顺序，Agent 按序找到第一个满足 `require_modules` 的解释器再执行：

```sh
# 由 routine.yml 的 interpreter 段生成，不写死在技能里
/opt/anaconda3/bin/python3 routines/shipment-sheet-sync/run.py --dry-run
```

执行通道：`shell_exec`（cwd = 项目工作区根，无需授权）。**不新增执行工具**——这是有意的：新增工具等于新增平台回归面，而 `shell_exec` 已经能表达"跑一条命令"。

### 4.4 回报：只读小回执

Agent 只读两样东西：
- `RUN_RESULT:` 那一行 JSON（约 200 token）
- `out/unknown.json`（只在 `code=3` 时读，只含未命中的少数行）

**不读整份 Excel**。这是 token 节省的主要来源：从"读两份表 + 逐行推理"（万级）降到"一条命令 + 一份回执"（百级）。

### 4.5 授权闸门（按 `side_effect` 分级）

| 等级 | 语义 | 闸门 |
|---|---|---|
| L0 | 只读（统计、审查、dry-run） | 直接执行 |
| L1 | 追加，可回退（发货单前插） | 执行前必须生成备份；备份失败即中止 |
| L2 | 原地修改 | 备份 + 幂等键 + `--dry-run` 先跑一遍并展示 diff |
| L3 | 不可逆外部（下单、付款、删除） | **必须人在环**；复用 `browser_workflow.external_actions` 的三态对账（`unknown` / `confirmed` / `not_performed`） |

L3 的红线（与既有约束一致）：流程包**不得**自行放宽授权。例如 1688 采购下单仍然是"Agent 备到提交前、付款按钮由人按"；磁盘清理的删除动作必须逐项确认或走系统废纸篓（可恢复），不能由 `run.py` 直接 `rm`。

### 4.6 与"注册成平台工具（C）"的关系

| 维度 | 流程包（A） | 平台工具（C） |
|---|---|---|
| 代码归属 | 项目工作区，随数据走 | sidecar 源码，属平台版本 |
| 生效范围 | 所在作用域 | 全局 |
| 发现 | 流程目录注入（元数据） | 常驻工具列表 |
| 调用 | argv + stdout | 类型化参数 + 结构化返回 |
| 改动成本 | 改文件即生效 | 改代码 + 重启 + 回归 |
| 出错半径 | 只影响该流程 | 平台级 |

升级路径：M1–M3 全走 A；只有当**同一个流程被 ≥2 个作用域使用**且调用频次足够高时，才在 M5 把它包成工具（内核 `run.py` 原样保留，只是多一层薄封装）。**不要反向操作**：先做工具再改流程，每次改动都要走平台发布。

### 4.7 实现落点（写在哪）

| 需要新增/改动 | 位置 | 说明 |
|---|---|---|
| 流程扫描 + 目录注入 | `sidecar/tlb_agent/routines_loader.py`（新） | 参照 `skills_loader.py` 的双层解析；只读，不执行 |
| 注入点 | 系统提示"可用流程"段 | 与技能目录并列，≤300 token |
| 执行 | 复用 `shell_exec` | 不新增工具 |
| L3 对账 | 复用 `browser_workflow` 的 `external_actions` | 已有 `unknown/confirmed/not_performed` 三态 |

---

## 5. Jev 决策模型的嵌入点

### 5.1 嵌在哪：只嵌在 `kind: decision` 的步骤

依据 `2026-10-15.md`（Proposed）的三层分层——**LLM 定高层目标与异常 → 决策模型在有限候选里选 → 程序执行与校验**——决策模型在本机制里只有一个落点：`steps[].kind == decision` 的那些分支。

三个实例场景对应的决策点：

| 流程 | 决策点 | 候选集（由程序生成） |
|---|---|---|
| 发货单整理 | SKU → 采购码数/采购价 | 该 SKU 在历史发货单里出现过的 (码数, 价格) 组合，去重后 ≤12 |
| 发货单整理 | 颜色归一化 | 已知中文颜色枚举 + 本次未命中的原始值，≤8 |
| 浏览器自动化 | 当前页动作与目标 | 编号元素表（`observe` 生成的可见元素快照），≤40 |
| 代码审查 | 告警处置（修/忽略/上报） | 规则命中的文件-规则对，≤20 |
| 磁盘清理 | 文件处置（删/留/上报） | 阈值命中的候选路径，≤30 |

### 5.2 硬约束：候选集必须由程序低成本生成

这是该记录自己写下的前提，也是本设计能省钱的根因：**候选生成的成本必须远低于"问一次大模型"**。

- `routine.yml` 里写 `candidates_from: run.generate_xxx_candidates`，指向 `run.py` 里的一个纯函数。
- 该函数返回固定 schema：

```json
{"point":"dp_sku_mapping","items":[{"id":"k3","label":"码数3 / 采购价27","evidence":"历史12行"}],"overflow":0}
```

- 硬限制：`max_candidates`（默认 12，上限 40）。超限**不是截断**，而是把 `overflow` 计数带上、直接升级到人（截断会让模型在残缺集合里选，比不问更糟）。
- 候选必须自带 `evidence`（为什么它在这里），否则决策无从校验。

### 5.3 三档后端与升级条件

`decision_points[].backends: [rules, model, human]`，`default_backend: rules`。

| 后端 | 触发 | 成本 | 适用 |
|---|---|---|---|
| `rules` | 默认；规则表命中唯一项 | 0 | 绝大多数批次 |
| `model` | 规则未命中 / 命中多项 / 需要打分 | 一次结构化选择调用 | 变化期 |
| `human` | L3 副作用 / 候选为空 / `overflow>0` / model 也给不出 | 一次确认 | 不可逆动作 |

升级条件写死在机制里（不是每个包自己判断）：
1. `candidates.items == []` → 升级
2. `overflow > 0` → 升级
3. `len(items) > 1` 且 `rules` 无法唯一命中 → `model`
4. `side_effect == L3` → 一律 `human`，**任何后端都不能替代**

### 5.4 决策日志与 A/B

每个决策点落一行到 `out/decisions.jsonl`：
`{ts, routine, point, candidate_count, overflow, backend, chosen, latency_ms, outcome}`

这是后续做"决策模型 vs 规则表"对照的唯一证据来源。**没有这份日志，不得声称决策模型有收益。**

### 5.5 明确不做的

- 不把 TypeSafe / d3 设为默认依赖：它是第三方服务，等于把页面与业务数据传出本机，需要显式选择传输策略；且 d3 全量约 26B，其延迟基准基于 MI325X，不代表 macOS 本地可跑。
- 不在 M1–M3 新增任何默认模型调用：`default_backend: rules`，`model` 必须显式开启。
- 不把 d3 的决策准确率当成验收指标：那是准确率，不是延迟或成本。

---

## 6. 契约校验与未知项策略

### 6.1 三层校验（顺序不可颠倒）

**第一层：结构校验（硬闸，`exit 2`）**
- `required_columns` 全部存在（按列名，不按位置）。
- 表头指纹 `header_fingerprint = sha1(列名序列)` 与 `rules.yml` 里记录的一致；不一致时**打印逐列 diff** 而不是笼统报错。
- 行数 > 0；`max_new_rows` 内。

**第二层：值域校验（软降级，收集不猜）**
- 枚举列（颜色、码数、状态）逐值比对 `rules.yml`。
- 未命中的值不推断、不丢弃、不中断，写入 `out/unknown.json`。

**第三层：不变式校验（写入后，`exit 1` 回滚）**
- 表头未被破坏；合并区总数 = 原数 + 新增；合并区偏移量 = 插入行数。
- 目标表行数增量 = 实际写入行数。
- 任一不成立 → 用备份回滚，报错。

### 6.2 复合字段：一个必须写进契约的实测事实

导出文件 `导出订单包裹-*.xlsx`（实测 7 行 × 13 列，0 合并区）里，`产品规格(中文)` **不是单值**，而是一个逗号拼接的复合字段：

```
适合宠物鞋码：XXL,产品颜色：红色,颜色名称：红色
适合宠物鞋码：XXL,产品颜色：浅绿色,产品颜色：荧光绿
```

第二例说明两件事：**同一个 key 可以出现多次**，且其中一个是别名（荧光绿 = 浅绿色）。

因此契约必须声明 `composite_fields`：

```yaml
composite_fields:
  - column: 产品规格(中文)
    separator: ","
    kv_separator: "："
    required_keys: [适合宠物鞋码, 产品颜色]
    allow_duplicate_keys: true
```

- 解析器取 `required_keys` 的第一个中文值；重复 key 交给决策点 `dp_color_norm` 归一化。
- `产品规格(原文)` 是俄语同构字段，只作交叉核对，不参与主映射。
- **不要**用 pandas 读这个文件：它会把单元格内的逗号当分隔符，导致列错位（这正是上一轮误判"表头有未命名列"的原因）。

### 6.3 未知项策略

两种，按副作用等级选择：

| 策略 | 适用 | 行为 |
|---|---|---|
| `collect_and_report`（默认） | L0–L2 | 未命中项写入 `out/unknown.json`，其余行正常处理，`exit 3` |
| `abort` | L3 | 任一未命中即中止，`exit 2`，不产生任何副作用 |

`unknown.json` 只装未命中的少数行，结构固定：

```json
{"routine":"shipment-sheet-sync","version":3,
 "items":[{"kind":"enum_miss","column":"产品颜色","value":"荧光黄","rows":[12,13],"suggest":"可能为浅绿色别名"}]}
```

### 6.4 格式变化时的完整时序

```
导出文件变了
  └─ s3_contract 结构校验
       ├─ 缺列 / 表头指纹变化 → exit 2 + 逐列 diff
       │     └─ Agent 停下来问人（不自动修复，不猜）
       └─ 结构 OK，值域未命中 → exit 3 + unknown.json（只含少数行）
             └─ Agent 读 unknown.json（几百 token）
                  ├─ 判断是新别名 → 追加 rules.yml（source: escalation）→ 重跑
                  ├─ 判断是新商品 → 问人补 SKU 映射 → 追加规则 → 重跑
                  └─ 判断不了 → 问人（附 unknown.json 原文）
```

关键在于：**变化的成本被压缩到"读一个小文件 + 追加一条规则"**，而不是"重新逐行推理整份 Excel"。这也是"脚本不会自动判断"这件事的正确应对——不是让脚本变聪明，而是让"需要聪明"的地方尽量小。

---

## 7. 发货单实例：怎么落进这套壳

### 7.1 输入与输出

| 项 | 值 |
|---|---|
| 输入 | `~/Downloads/导出订单包裹-*.xlsx`，取 mtime 最新 |
| 目标 | `公司资料/发货单.xlsx`（Sheet1，42 行 × 13 列，**35 处合并区**） |
| 备份 | `公司资料/backups/发货单_{ts}.xlsx`（沿用现有 `发货单_备份_日期` 习惯） |
| 产出 | `out/采购清单_{ts}.md`、`out/unknown.json`、`out/decisions.jsonl` |
| 副作用 | **L1**（表头下前插，备份可回退） |

### 7.2 列映射（导出 → 发货单）

| 发货单列 | 来源 | 说明 |
|---|---|---|
| 平台单号 | `订单编号` | 直接 |
| ozon码数 | `产品规格(中文)` → key `适合宠物鞋码` | 复合字段解析 |
| 颜色 | `产品规格(中文)` → key `产品颜色` | 取中文名；重复 key 走 `dp_color_norm` |
| 销售价 | `币种` + `产品单价(RMB)` | 格式 `CNY 47`，以 golden 样本锁死 |
| sku | `平台SKU` | 直接（如 `A#600813271277_Красный_3_03`） |
| 数量 | `产品数量` | 直接 |
| 采购码数 | `rules.yml` 的 `sku_map` | 由 SKU 尾段推（`_3_03` → 3） |
| 采购价 | `rules.yml` 的 `sku_map` | 按码数档位 |
| 发货时间 / 状态 / 采购单号 / 运费 / 运单号 | 留空 | 由后续采购/发货环节填 |

### 7.3 `rules.yml` 内容（首版）

```yaml
version: 1
rules:
  - id: color-alias
    kind: mapping
    map: {荧光绿: 浅绿色}
    source: history
  - id: size-code
    kind: mapping
    map: {XXL: 3, L: 8}      # 由平台SKU尾段编码，历史行抽取
    source: history
  - id: base-price
    kind: mapping
    map: {XXXS: 24, XS: 24, S: 24, M: 24, L: 27, XL: 27, XXL: 27}
    source: history
  - id: freight-single
    kind: threshold
    rule: 单套采购单价 = 基础价 + 6，运费 0
    source: history
  - id: freight-multi
    kind: threshold
    rule: 多件按基础价，每单运费 10，实付 = 商品合计 + 运费
    source: history
```

**待确认项**：L 红色 `Красный_8_08` 存在 ¥27 与 ¥33 两种历史采购价，取值必须由用户确认后写入，不得由脚本猜。

### 7.4 合并单元格（最高风险点）

`openpyxl` 的 `insert_rows` **不会**自动搬移合并区与样式。35 处合并区（`发货时间` / `状态` / `采购单号` / `运费` / `运单号` 列）必须显式处理：

1. 插入前记录所有 `merged_cells.ranges`。
2. `insert_rows(row=2, amount=n)`。
3. 对每个原合并区：`unmerge` → 起始行/结束行各 `+n` → 重新 `merge`。
4. 复制首行样式到新增行（`copy` 样式对象，不是赋值）。
5. 第三层不变式校验：合并区总数与偏移量必须与预期一致，否则回滚。

### 7.5 安全与幂等

- **锁文件**：存在 `.~发货单.xlsx`（WPS/Excel 正在编辑）→ `exit 4`，拒绝写入。
- **唯一键去重**：`订单编号 + 平台SKU`；已存在则跳过并计入 `deduped`。
- **幂等**：同一份导出文件重复执行，第二次 `new=0`，不产生新行。
- **备份失败即中止**：备份写不出来就不允许改目标表。

### 7.6 该实例的 `routine.yml`（可直接抄）

```yaml
schema_version: 1
id: shipment-sheet-sync
title: 订单包裹导出 → 发货单插入
status: experimental
scope: project

trigger:
  keywords: [发货单, 订单包裹, 采购清单, 发货单同步]
  description: 把 Ozon 订单包裹导出整理进发货单.xlsx，并输出采购清单

side_effect: L1

interpreter:
  prefer:
    - /opt/anaconda3/bin/python3
    - /Users/wuguirong/sourceCode/trilobite/sidecar/.venv/bin/python3
  require_modules: [openpyxl]
  forbid_modules: [pandas]

inputs:
  - {name: export_file, kind: glob, pattern: "~/Downloads/导出订单包裹-*.xlsx", pick: newest_mtime, required: true}
  - {name: target_sheet, kind: file, pattern: "发货单.xlsx", required: true}

outputs:
  - {name: backup, kind: file, path_template: "backups/发货单_{ts}.xlsx"}
  - {name: purchase_list, kind: file, path_template: "out/采购清单_{ts}.md"}
  - {name: unknown, kind: file, path_template: "out/unknown.json"}

steps:
  - {id: s1_locate,  kind: run,      title: 定位最新导出文件与目标表}
  - {id: s2_parse,   kind: run,      title: 解析导出（含复合字段拆解）}
  - {id: s3_contract,kind: check,    title: 契约校验}
  - {id: s4_map,     kind: decision, point: dp_sku_mapping, title: SKU → 采购码数/采购价}
  - {id: s5_color,   kind: decision, point: dp_color_norm,  title: 颜色归一化}
  - {id: s6_dedupe,  kind: run,      title: 按唯一键去重}
  - {id: s7_insert,  kind: run,      title: 表头下前插并搬移合并区}
  - {id: s8_report,  kind: run,      title: 输出采购清单}

decision_points:
  - id: dp_sku_mapping
    candidates_from: run.generate_sku_candidates
    max_candidates: 12
    backends: [rules, model, human]
    default_backend: rules
  - id: dp_color_norm
    candidates_from: run.generate_color_candidates
    max_candidates: 8
    backends: [rules, model, human]
    default_backend: rules

validation:
  required_columns: [订单编号, 产品单价(RMB), 产品规格(中文), 产品数量, 平台SKU]
  composite_fields:
    - column: 产品规格(中文)
      separator: ","
      kv_separator: "："
      required_keys: [适合宠物鞋码, 产品颜色]
      allow_duplicate_keys: true
  invariants:
    - target_header_matches: [平台单号, ozon码数, 颜色, 销售价, sku, 数量, 发货时间, 状态, 采购价, 采购码数, 采购单号, 运费, 运单号]
    - merged_ranges_shifted: true
    - unique_key: [平台单号, sku]
  allow_extra_columns: true

on_unknown:
  strategy: collect_and_report
  path: out/unknown.json

budget:
  max_runtime_s: 60
  max_new_rows: 200

provenance:
  created_from: 会话《Excel 订单包裹信息插入发货单》(2026-10-14 / 2026-10-16)
  created_at: 2026-11-30
```

---

## 8. 分阶段实施与验收标准

| 阶段 | 内容 | 产出 | 验收标准（可核对） |
|---|---|---|---|
| **M0 契约冻结** | 写 `routines_loader.py`（扫描 + 目录注入）+ `routine.yml` schema 校验器 | 契约文档 + 校验器 | ① 两层解析顺序正确（同名项目级覆盖平台级，回执注明命中层）② 非法 `routine.yml`（缺必填/`scope` 与位置不符/`id` 与目录名不符）被拒并给出字段名 ③ 目录注入 ≤300 token ④ 单测覆盖上述三条 |
| **M1 发货单跑通（dry-run 优先）** | `run.py` 全流程 + `rules.yml` 首版 + golden 2 批 | 可执行流程包 | ① `--dry-run` 对 10/14、10/16 两批历史输入，产出与当时人工结果**逐单元格一致** ② 缺列样本 `exit 2` 且打印逐列 diff ③ 存在 `.~发货单.xlsx` 时 `exit 4` ④ 真跑后合并区总数 = 原 35 + 新增，偏移量 = 插入行数 ⑤ 备份文件生成且可打开 ⑥ 同文件重复执行 `new=0` |
| **M2 未知项升级闭环** | `unknown.json` + 追加规则 + `--from-unknown` 重跑 | 端到端升级路径 | ① 构造一个新颜色，`exit 3` 且 `unknown.json` 只含受影响行 ② Agent 追加一条 `source: escalation` 规则后重跑成功 ③ 第二次同输入不再产生 unknown |
| **M3 第二个流程验证抽象** | 磁盘清理（L3，先只做 `--dry-run`） | 第二个包 | ① **不改 `routine.yml` 字段定义**即可接入 ② 若不改字段接不进去，记录缺口并回改契约（这是抽象是否成立的判据） ③ L3 闸门生效：未确认不执行删除 |
| **M4（可选）决策点后端 + A/B** | `model` 后端 + `decisions.jsonl` | 对照数据 | ① `default_backend` 仍为 `rules` ② `decisions.jsonl` 同时含 rules 与 model 两组记录 ③ 给出同批次的正确率与耗时对照 ④ 未达标则保持关闭 |
| **M5（可选）升级为平台工具** | 薄封装成 sidecar 工具 | 工具 | ① 仅当同一流程被 ≥2 作用域使用 ② 内核 `run.py` 未改写 ③ 回归测试全绿 |

依赖关系：M0 → M1 → M2 → M3；M4、M5 独立，且都可否决。

---

## 9. 风险与未决

| 风险 | 影响 | 处置 |
|---|---|---|
| 合并单元格偏移写错 | 发货单结构损坏 | 第三层不变式校验 + 备份回滚；M1 验收第 ④ 条专门测 |
| 导出模板变化 | 静默错位 | 表头指纹 + 逐列 diff + `exit 2`；**不自动修复** |
| 复合字段内新增 key | 漏字段 | `required_keys` 校验；新 key 进 `unknown.json` |
| 解释器探测失败 | 命令直接失败 | `require_modules` 前置探测，失败即报错不降级 |
| 通用化过早 | 抽象与真实需求不符 | M3 用第二个真实流程验证，允许回改契约 |
| L3 流程越权 | 不可逆副作用 | 机制级 `human` 后端，流程包无权放宽 |
| Jev 收益未测 | 白花成本 | M4 只做 A/B，`default_backend: rules`，无日志不得声称收益 |
| 技能/流程发现失败 | Agent 不知道有包 | 流程目录注入（元数据）+ 触发词覆盖用户常用说法 |

未决：
1. 采购价 `Красный_8_08` 的 ¥27 / ¥33 双价取值，需用户确认。
2. 平台级 `routines/` 目录是否需要独立于 `skills/` 再建一层配置（当前设计为直接扫目录）。
3. `model` 后端的具体选型（现有 LLM 结构化输出 vs 轻量决策模型）留到 M4 测量后决定。

---

## 10. 与既有构件的关系

| 既有构件 | 关系 |
|---|---|
| `skills`（SKILL.md） | 技能是提示词，不执行；流程包是程序。流程目录注入与技能目录并列，不重复 |
| `browser_workflow` | 它是会话跨轮检查点，不是可复用程序；本设计复用它的 `external_actions` 三态对账，不复用名字 |
| `shell_exec` | 流程包的唯一执行通道，不新增并行通道 |
| 应用平台（2026-10-13） | 同方向但更重（生成带界面的应用）。流程包是轻量、无界面路线；两者未来可在"系统级 + 不可变版本"上对接，现在不合并 |
| `2026-10-15` Jev 记录 | 提供三层分层与"候选集由程序生成"的前提；本设计是它在非浏览器场景的落地形态 |
