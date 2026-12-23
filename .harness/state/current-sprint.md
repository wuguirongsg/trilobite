**当前增量（2026-12-23 BUILD / VERIFY，0.4.161→0.4.164）**：apps目录迁移、本地终端内核与独立窗口/主Agent工具适配已交付；真实macOS隔离冒烟通过。完整状态以features.json为准。下一步T03 SSH连接管理，然后组合/性能和SFTP；原项目未完成验收继续保留。证据：`docs/testing/2026-12-23-collaborative-terminal.md`。

**当前用户授权（2026-12-23 PLAN → BUILD）**：按已确认协作终端设计拆分T00–T06并开始实现；产品应用采用apps/browser与apps/terminal，先完成浏览器迁移，再顺序建设终端。默认 Session 阶段：BUILD。功能状态仅见features.json，旧验收继续保留。计划：`docs/design/2026-12-23-collaborative-terminal-plan.md`。

**当前增量（2026-12-16 BUILD / VERIFY · experimental，0.4.157→0.4.158）**：语音前台/B分流已接常驻委托与进度、同模型语义决策、普通领域步骤复核/同步互动豁免、有源交接及防双边执行。旧插话/播放ack路径保留；657后端/57前端及最终53定向通过、TS/版本检查通过，真实模型分工准确率与麦克风体验待验，feat-voice-task-routing保持false。见 `docs/testing/2026-12-16-voice-b-routing.md`。

**此前增量（2026-12-16 BUILD / VERIFY · experimental）**：0.4.157 将视觉命中融入当前语音对话，语音请求自动打开旁边的独立小预览并开始条件判断。默认观察时长仍为30分钟，三秒限速和按时长计算的次数上限保留。关闭预览停止采集，收起工作台不影响观察。真实系统窗口与播报体验待验。见 [本次记录](../registry/sessions/2026-12-16-1024.md)。

**此前增量（2026-12-15 BUILD / VERIFY · experimental）**：0.4.155 接入语音观察请求及内部运行关注，区别采集状态、人工选源及独立模型外发确认。任务订阅持久化，终态通知复用语音通知并提供关麦时的界面提醒。持续视觉观察仍依赖可见工作台，实机待验收。此前 1A–1E 长稳待验收，实时模型暂不实施。见 [第一阶段记录](../registry/sessions/2026-12-15-1118.md)。

**Tbrowser 打包链路端到端通过（2026-12-08 BUILD/VERIFY·windows，0.4.148→0.4.149）**：补齐构建环境后（Ninja 1.12.1 + CMake 3.31.6，均装在数据根 `tools/` 下，未改系统环境变量，删目录即可回滚），整个 Tbrowser crate 在 Windows 完成构建。过程中定位并修复两处真缺陷：(1) `bundle.rs::profile_dir` 不识别 `CARGO_TARGET_DIR`，会去 manifest 下的 `target` 找产物；(2) `win_bundle::locate_runtime` 只搜 `target/<profile>/build`，而 `build.build-dir` 会把 build script 输出放到同级 `cargo-build`，于是运行时明明解压成功却报找不到。证据：`cargo test --bins` 13 passed；`cef-c0-bundle.exe` 实际打包 236 个文件；产物含两个 exe、`libcef.dll` 等 7 个 dll、`resources.pak` 与 `chrome_*.pak`、`icudtl.dat`、`v8_context_snapshot.bin`、`locales` 220 项，且不含 `include`/`lib`/`.lib`；**启动产物后 CEF initialized、content browser created、tab bound**，运行时确实可用。GPU 进程在 RX 5500 XT 上因直接合成失败回退软件渲染，属既有显卡环境问题，不影响启动。`feat-win-tbrowser-files` 仍为 `false`：打包已端到端，但「网页选择文件 → 原生对话框 → 回传路径」需人工点一次。

**Tbrowser Windows 文件对话框与打包交付（2026-12-08 BUILD/VERIFY·windows，0.4.147→0.4.148）**：补齐 W9 两项能力。新增 `win_dialog.rs`（`GetOpenFileNameW` / `GetSaveFileNameW` / `SHBrowseForFolderW`，覆盖取消、多选、目录、保存）与 `win_bundle.rs`（定位 CEF 运行时、复制可执行文件与运行时、跳过 include/lib/CMake 开发文件）；`win.rs::pick_files` 改为委托，`bundle.rs` 增加 Windows 分支且 macOS 路径逐字未改。两个新模块**刻意不依赖 cef 类型**——本 crate 的 `cef-dll-sys` 需要 CMake + Ninja，本机缺 Ninja 会在 build script 阶段直接失败，拆分后仍可用 `rustc --test` 独立验证。证据：`rustc --test win_dialog.rs` 6 passed（含 `OPENFILENAMEW`=152 / `BROWSEINFOW`=64 布局断言、多选缓冲区解析、委托签名契约）、`win_bundle.rs` 4 passed（运行时根探测、开发文件不混入安装目录、缺 exe 报错可诊断）、`bundle.rs` Windows 分支 `rustc --emit=metadata` 独立编译通过。**未验**：`cargo check` 整个 crate 仍受 Ninja 阻塞，故「网页选文件 → 宿主收到路径」与真实打包产物均未端到端验证，`feat-win-tbrowser-files` 保持 `false`。

**剪贴板粘贴人工验收通过（2026-12-08 VERIFY·windows，0.4.147）**：用户确认从资源管理器复制文件后应用内粘贴导入成功。`feat-win-clipboard-files` 由 `false` 改为 `true`，REQ-9 标记完成。批次C 至此两项（W5、W7）全部验收，无遗留。

**Windows批次C交付（2026-12-07 BUILD/VERIFY·windows，0.4.146→0.4.147）**：剪贴板与资源探测补齐（W5、W7）。`workspace_fs` 新增 `CF_HDROP` 读取（`OpenClipboard` / `GetClipboardData` / `DragQueryFileW`），解析抽成 `parse_file_drop` 以便用合成 `DROPFILES` 内存块测试，只读不写、不覆盖用户剪贴板；`status_telemetry` 用 `GetProcessTimes` + `K32GetProcessMemoryInfo` 取 CPU 累计时间与工作集；`runtime_hardware` 的 `unix_memory`/`unix_available_disk` 改名 `host_memory`/`host_available_disk`（原名已不准确），Windows 走 `GlobalMemoryStatusEx` 与 `GetDiskFreeSpaceExW`，加速器仍返回未知、不编造显存。证据：`cargo check --all-targets` 通过（仅既有 warning）；status_telemetry 7 passed（含真实数值与未知 pid 返回 None）、runtime_hardware 2 passed（总内存/可用内存/可用磁盘实测非零）、剪贴板解析 2 passed、剪贴板冒烟 1 passed。**未验**：真实「资源管理器复制 → 应用内粘贴」需在运行中的应用里人工确认，故 `feat-win-clipboard-files` 保持 `false`；其余两项（`feat-win-resource-telemetry`）已置 `true`。Cargo.lock 的 `tlb-tauri` 版本借本次 bump 一并同步到 0.4.147（此前两次 bump 未更新，锁文件停在 0.4.143）。

**Windows批次B2交付（2026-12-07 BUILD/VERIFY·windows，0.4.145→0.4.146）**：语音受限读取器补上 Windows 实现（W1）。`open_scoped` 在 Windows 分派到 `_open_scoped_windows`，经 `msvcrt.open_osfhandle` 产出真 fd，因此 `read_bytes`、`file_query`、文档读取与历史 JSON 全部无需改动；目录枚举因 `os.scandir` 不接受句柄而另走 `_entries_windows`。四道校验叠加：逐层 `FILE_FLAG_OPEN_REPARSE_POINT` 检查、`GetFinalPathNameByHandleW` 复核可信根、`nNumberOfLinks` 拒绝硬链接、`O_BINARY` 保证字节完整。**已如实记录弱化点**：Windows 无 `dir_fd`/`O_NOFOLLOW`，「先检查后打开」存在极窄替换窗口，不等价于 POSIX descriptor walk，代码注释与设计文档均已写明。证据：read_tools 20 passed（原 11 passed/11 skipped，5 处 POSIX 跳过已拆除）、context_queries 21 passed（四种真实文档）、全量 voice 599 passed；真实子进程端到端列出目录、读出 `version.json` 且 hash 正确、按名扫 510 文件/按内容扫 701 文件、解析 docx 成功。唯一失败 `test_voice_progress.py::test_runtime_progress_is_paced...` 与本批无关（该测试与 `voice/progress.py` 本轮均未改动，不经 `query_worker`）。未验：POSIX 分支代码路径未改但未在 POSIX 机器复跑；Windows 用户自建 ANSI 编码文件仍需显式指定 `encoding`（既有编码契约，非 W1 范围）。

**Windows批次B1交付（2026-12-07 BUILD/VERIFY·windows，0.4.144→0.4.145）**：日程脚本平台契约落地（W3）。shell 脚本在 Windows 落 `.cmd` 并由 `COMSPEC` 执行（`/d /s /c`），启动加 `CREATE_NO_WINDOW|CREATE_NEW_PROCESS_GROUP` 并绑定 `KILL_ON_JOB_CLOSE` 的 `WindowsJob`，超时先关 job 回收整棵树再补 `proc.kill`；job 建不起来或 assign 失败一律告警并记 `tree_stop=single-process`，不静默降级；输出解码复用 shell 执行器的 `_decode_output`（Windows 控制台 cp936，硬解 UTF-8 会把中文变替换字符）。证据：`pytest tests/test_schedule_script_runner.py` 5 passed（平台扩展名、成功、退出码 3、超时后派生进程消失且 `tree_stop=job`、中文输出可读）。未验：无控制台窗口闪现未做肉眼确认（仅由 `CREATE_NO_WINDOW` 保证）；POSIX 分支代码路径未改动但未在 POSIX 机器上复跑。

**Windows批次A交付（2026-12-07 BUILD/VERIFY·windows，0.4.143→0.4.144）**：按`docs/design/2026-12-07-windows-adaptation-remediation.md`完成四项平台契约修复并取得Windows原生证据：本地语音解释器按平台布局（venv/Scripts/python.exe，状态检测与安装后检查共用同一属性，标准布局下engine_ready为真；pytest 48 passed）；TUI残留回收不再无保护访问`signal.SIGKILL`（Windows走TerminateProcess、用户可见措辞按平台、`pgrep`复核明确报不可用，真实残留进程回收成功；pytest 70 passed）；工作区路径拒绝有根/盘符相对/设备与UNC前缀（cargo test 27 passed，含此前在Windows上失败的两条）；版本校验对CRLF检出免疫且真实漂移仍报错（临时根三态验证）。仅批次A四项；语音文件与Office/PDF读取、日程脚本进程树、系统文件粘贴、资源探测、隔离评测未动，仍为缺口。

**当前授权（2026-12-07 PLAN→BUILD·windows）**：用户批准四批修复计划，批次A已交付。后续：B恢复核心链路（日程脚本平台契约与进程树、语音句柄级安全读取）、C桌面交互与资源探测、D隔离评测与Tbrowser需另行授权。不改监督层（凭据边界、代际指针与回退、评测基线与晋升规则），不删除POSIX安全闸门，未取得Windows原生证据前不改`passes`。见`docs/design/2026-12-07-windows-adaptation-remediation.md`与REQ-7~REQ-10。

**本轮交付（2026-11-22 BUILD/VERIFY·experimental，0.4.117→0.4.118）**：E3c-D固定权重新开发图诊断和用户选择的只读真实依赖实例已交付；117检查、552960节点独立重跑与真实环境快照重放一致。仅两项工程验收完成，领域学习/组合修复/R/E/S/V未通过，详见`docs/testing/2026-11-22-graph-cognition-diagnostic-demo.md`及features。

**本次授权（2026-11-22 BUILD/VERIFY·experimental）**：继续E3c-D固定权重新开发图定位，并按用户选择完成软件依赖/环境兼容性真实输入最小实例。两项先冻结协议，分别验诊断工程与只读可重放链路；不代表E3b组合、领域学习或R/E/S/V通过。见`docs/design/2026-11-22-graph-cognition-diagnostic-demo.md`。

# 当前阶段目标

**E3b本轮交付（2026-11-22 BUILD/VERIFY·experimental，0.4.116→0.4.117）**：四方式五种子20轨迹完成，全部未整体通过，E3b保持false。关系隔离＋全部回放通过取得/保持/纠正/最终有效任务/J7回归，AB共同使用最差种子63.49%/64.44%未达70%。111检查、100阶段19261440输出一致，160正式/32开发续训切点及receipt全部精确；边界修复仅完整步，非驻留图状态。577证据文件归档；旧E3a失败及历史状态不改，未接LLM/产品。下一步用新开发诊断定位组合误差并重新冻结，不调本确认集。见`docs/testing/2026-11-22-graph-cognition-retention.md`。

**E3a本轮交付（2026-11-21 BUILD/VERIFY·experimental，0.4.112→0.4.113）**：四方式五种子20条顺序反馈轨迹完成，四方式均未通过完整冻结门槛，E3a保持false。回放通过新规则取得、同事实纠正、未共同训练关系组合及J7回归；种子0旧B六题普通/长图下降16.67/18.75个百分点，超过5点底线。模块保护旧参数但学习不足，选定续训切点另发现未保存冻结槽残留梯度；原失败保留并补充审计，修复后须新冻结。未接LLM/产品，完整E3/驻留状态/应用未验。见`docs/testing/2026-11-21-graph-cognition-continual.md`。

**J7本轮交付（2026-11-21 BUILD/VERIFY·experimental，0.4.109→0.4.110）**：J7四条件五种子20模型完成，softmax最难组合六题96.09%（92.19%–98.44%），近容量max18为50.31%，原max16为45.62%，sigmoid为50.16%；softmax通过全部冻结基础/成对门槛和联合先导帮助，其余三组未整体通过。93检查、20检查点510组9400320节点输出及46080重命名输出核验一致。生成上限修订保留原种子/任务/门槛，失败日志、采样AST审计和旧/新开发一致性入档；仅J7受控条目true，J3历史通过及完整E1/E2/J4/J5/J6原状态保持。未接LLM、未验证持续学习/运行持久化/真实应用，下一轮须新冻结。见`docs/testing/2026-11-21-graph-cognition-attention.md`。

**当前用户授权J7（2026-11-20 BUILD/VERIFY·experimental）**：回到图核心验证Transformer注意力。原max16/近容量max18/两头softmax/独立sigmoid门控四组五种子，新的七组隐藏图和三组成对图，正式前冻结；先验/事件缓存不变，不接LLM、不启动E3或真实应用。J7暂false，历史状态保持。见`docs/design/2026-11-20-graph-cognition-attention-j7.md`。

**应用分工澄清（2026-11-20 DESIGN·planned）**：用户倾向LLM写入结构化知识并调用图计算辅助分析，作为近期应用优先定位。图模块继续研究持续学习/记忆；最小写入、推理、修订接口区分来源陈述、假设分支、规则推导与神经预测。补充解析/写入/调用/图计算/最终表达分层对照；无实现或训练，features/版本不变。见`docs/design/2026-11-20-llm-graph-reasoning-tools.md`。

**Transformer候选（2026-11-20 DESIGN·planned）**：核查GAT/HGT/Graphormer/Relphormer，关系感知局部注意力可作为持续学习图核心候选；注意力选择、上下文适应和反馈参数学习分开验证。保留数量/中性前提、撤销、旧知识及恢复回归；不预设注意力解决逻辑或抗遗忘。无实现/训练，features及版本不变。见`docs/design/2026-11-20-graph-cognition-transformer.md`。

**持续学习目标澄清（2026-11-20 DESIGN·planned）**：用户优先期望部署后持续学习与记忆，并利用预训练未覆盖的新知识分析推理。将原E3反馈学习与迁移作为近期研究主线；J系列稳定性保留基础回归，不能代表已实现新规则学习。新增分阶段知识族/正反例反馈、未见实体、旧任务遗忘、纠正及持久化实验候选，正式预算与门槛待冻结。本轮仅文档，无新训练、feature或版本变化。见`docs/design/2026-11-20-graph-cognition-continual-learning.md`。

**研究定位澄清（2026-11-20 DESIGN·documented）**：相关原始研究已存在，当前为探索原型而非已证首创。手册补充前作和新颖性边界；LLM协作为候选应用路线，图核心可独立运行。补充任务依赖、故障诊断等候选应用与具体事件链，均未实现。下一轮先匹配已有方法，具体方案仍planned；无新训练或feature状态变化。见`.harness/registry/decisions/2026-11-20-graph-cognition-positioning.md`。

**研究手册交付（2026-11-20 RETRO/DESIGN·documented）**：用户要求汇总完整方案、训练经验和预期目标，已整理`docs/research/graph-cognition-lab-handbook.md`，并增加实验README入口。包含E1a至J6方法/结果/边界、下一轮待冻结候选、复现流程、证据索引及应用关口；未启动新实验，features与版本保持。

**J6本轮交付（2026-11-20 BUILD/VERIFY·experimental，0.4.108→0.4.109）**：J6训练覆盖×sum/max四条件五种子20模型完成：未见五输入六题全对29.53%/43.28%/71.72%/91.25%，max混合最难组合49.69%；普通中性一条变化0.94%，未见组合/深层约3.5%–4.0%，四候选均未过整体门槛。81检查、20检查点500组9216000输出回放一致，seed0开发四检查点一致；J6/J4/J5/完整E1/E2保持false，J3历史窄受控通过保留。明确R/E/S/V应用关口，尚未接真实应用。 下一步规范语义消息/局部组合与中性不变性训练须重新冻结；状态保存恢复及真实任务旁路仍未开始。见`docs/testing/2026-11-20-graph-cognition-arity.md`。

**当前用户授权J6（2026-11-20 BUILD/VERIFY·experimental）**：重训双输入/混合输入×sum/max四条件五种子；新七组图及三组成对不变性，先冻结后测试；同步细化有限应用R/E/S/V标准。J6暂false，真实任务/应用未开始。见`docs/design/2026-11-20-graph-cognition-arity.md`。

**J5本轮交付（2026-11-20 VERIFY·experimental，0.4.107→0.4.108）**：J5固定五个J4检查点，三组576基础世界/2880图、五探针成对测试完成。普通组中性一条目标变化20.97%→消息缩放3.23%，仍高于1%；仅入度21.18%，精确重复边去重变化0但不解决中性输入。五方案均未过全部冻结门槛；72检查及375组6912000输出回放一致，J5/J4/完整E1/E2仍false，J3既有通过保留，未接应用。 下一步可变入度训练×聚合结构的新冻结对照仍planned，持久化及实际应用未开始。见`docs/testing/2026-11-20-graph-cognition-paired.md`。

**当前用户授权J5（2026-11-20 VERIFY·experimental）**：固定J4五种子缓存检查点，新增中性/重复前提的成对语义不变性测试；推理时消息缩放×入度通道控制及精确边去重；全新三组图、五种变换，正式预测前冻结。J5、完整E1/E2/J4暂false，J3历史通过保留；未接真实应用。见`docs/design/2026-11-20-graph-cognition-paired.md`。

**J4本轮交付（2026-11-20 BUILD/VERIFY·experimental，0.4.106→0.4.107）**：J4四条件五种子20模型完成：入边缓存＋转发撤销普通双输入六题全对98.54%、冗余撤销正确99.31%；三输入六题35.83%、unknown误报21.40%，组合外推34.90%。四方案均未过J4门槛；65检查、20检查点220组3709440输出回放一致，J4仍false，J3既有通过保留，未接应用。 下一步可变入度的成对语义不变性测试仍planned；持久化/真实旁路未开始。见`docs/testing/2026-11-20-graph-cognition-evidence.md`。

**当前用户授权J4（2026-11-20 BUILD/VERIFY）**：继续多证据汇合、四态冲突与撤销/恢复验证；事件pool/入边cache×转发/丢弃撤销四条件，五种子、七组新隐藏图；冻结后评测。J3历史通过保留，真实应用尚未接入。见`docs/design/2026-11-20-graph-cognition-evidence.md`。
**本轮交付（2026-11-20 BUILD/experimental，0.4.105→0.4.106）**：用户反馈机器人表情是随机变化的，要求改成内在情绪驱动并评估表情类型是否够用。已删除安静态 `elapsed % 60` 相位轮播，改为四维情绪状态（energy/tension/warmth/focus）+ 14 种真实事件刺激（语音阶段、工具步骤结局、desire 状态、指针靠过来）+ 指数衰减回基线 + 情绪→眼型映射；新增 attentive（专注倾听）眼型，眼睛呼吸幅度随情绪强度变化。companion 目录 296 项 vitest、tsc、UI 生产构建通过；真实桌面观感未验收，`feat-companion-emotion-expression` 保持 false。见 `.harness/registry/sessions/2026-11-20-1649.md`。


**J3本轮交付（2026-11-19 BUILD/VERIFY·experimental，0.4.104→0.4.105）**：J3四条件五种子20模型完成，事件短/宽方案通过九组全部冻结门槛；极长组合六题平均96.41%、最差种子/组91.02%，静默变化0。宽延迟持续方案准确率高但最大静默变化6.25%未过。51检查通过，270组414720答案回放一致；J3受控条目true，完整E1/E2及J1/J2仍false，未进入应用。 应用旁路尚未开始；下一步扩展语义/拓扑及撤销与持久化。见`docs/testing/2026-11-19-graph-cognition-holding.md`。

**当前用户授权J3（2026-11-19 BUILD/VERIFY）**：继续受控稳定性阶段，短/宽训练延迟×持续/事件触发更新四条件、5种子、9组新隐藏图，冻结后评测；增加极长等待、完全静默、二次修订和最差种子底线。应用旁路尚未开始，见`docs/design/2026-11-19-graph-cognition-holding.md`。

**J2本轮交付（2026-11-19 BUILD/VERIFY·experimental，冻结版本0.4.104）**：J2四条件五种子20模型完成：普通首次晚到写入两题正确0.625%→100%；显式支撑约束最难组修订四题52.40%，最差种子11.72%，仍未过门槛。39检查通过，210组345600答案回放一致；四候选均失败，E1/E2/J1/J2保持false，未接Agent。 下一步训练内长延迟覆盖与事件驱动保持/更新对照仍planned。见`docs/testing/2026-11-19-graph-cognition-revision.md`。

**当前用户授权J2（2026-11-19 BUILD/VERIFY）**：继续验证首次晚到写入、unknown传播和修订一致性；2×2训练经历/显式支撑位，5种子、全新6组隐藏图，正式测试前冻结。仅旁路实验，历史E1/E2/J1保持false，见`docs/design/2026-11-19-graph-cognition-revision.md`。

**J1本轮交付（2026-11-19 BUILD/VERIFY·experimental，0.4.101→0.4.102）**：J1四方案五种子共20模型完成；同一门控网络普通记忆/推理F1 0.9995/0.9953，组合外推0.8105/0.7598、修订四题全对0.4620，未过预设门槛。260组199680答案回放一致，28检查及2项hash篡改拒绝通过；E1/E2/J1仍false，未接产品Agent。 下一步优先晚到首次写入、unknown传播和修订一致性；后续尚未执行。见`docs/testing/2026-11-19-graph-cognition-joint.md`。

**当前用户授权J1（2026-11-19 BUILD/VERIFY）**：继续实验，在一个共享节点更新/读出网络中同时验证事实记忆、关系组合与新事实修正。四候选/对照、5种子、5类隐藏测试，先冻结再评估。新增feat-graph-cognition-j1；E1/E2历史完整验收不变，不接产品Agent或真实目标。见`docs/design/2026-11-19-graph-cognition-joint.md`。

**本轮续验交付（2026-11-19 BUILD/experimental，0.4.100→0.4.101）**：E1b/E2a共45模型、五种子及晚到修正探针完成。组合长路径脉冲有/无电位F1 0.8658/0.8653，但增益区间宽，未证等效。长延迟记忆连续＋电位0.9644、脉冲＋电位0.6222、GRU0.8383；晚到真实修正两题都对0.925/0.410/0.715。320组/130800条保存预测回放一致，18项检查通过。两个网络分别验证，不是统一思考系统；完整E1/E2仍false，未接Agent。见`docs/testing/2026-11-19-graph-cognition-followup.md`。

**当前用户授权续验（2026-11-19 BUILD/VERIFY）**：用户要求继续验证。实施E1b前向二值/平滑×电位保留/不保留的重训控制，以及E2a当前事实的流式保留/修正、GRU与精确存储对照。正式测试前冻结，E1b全新隐藏图，E2a新时间序列；E1/E2完整功能保持false，不接主Agent、不启动真实目标。见`docs/design/2026-11-19-graph-cognition-followup.md`。

**本轮旁路实验交付（2026-11-19 BUILD/experimental，0.4.98→0.4.99）**：E1a五种子、四模型训练及隐藏测试完成，冻结核心611e8ecf未按测试调参。LIF平均F1：同深度1.0000、未见组合0.9667、长路径0.8981、组合长路径0.8723；最难组最低种子0.7531。80组检查点回放/50,400预测一致，9项针对性检查通过；抽象三状态单路径不替代完整E1，passes=false，E2–E4未执行。见`docs/testing/2026-11-19-graph-cognition-e1a.md`。

**当前用户授权旁路实验（2026-11-19 BUILD/experimental）**：用户明确“那你来实验吧”，先实施独立E1a：无LLM抽象三状态关系组合、普通图网络/脉冲网络与扩散/浅层对照、五种子隐藏测试与干预。E1完整语义验收另记feat-graph-cognition-e1，未过不得改passes；本轮不启动E2–E4或真实目标，不接入主流程。方案见`docs/design/2026-11-19-graph-neural-cognition-experiments.md`。

**本轮交付（2026-11-18 BUILD/experimental，0.4.97→0.4.98）**：用户确认实施第三阶段首版。Excalidraw 版本与资源按需构建，语音按步骤更新、存档、播报，历史固定版本及另存接入。真实 Chromium、隔离 macOS WebView 和十段合成回执通过，真实模型、麦克风和应用重启待验。见 `docs/testing/2026-11-18-excalidraw-whiteboard.md`。

**本轮交付（2026-11-18 BUILD/experimental，0.4.94→0.4.95）**：语音按需调用已配置 MCP 服务，复用 MCP 工具确认与审计并接语音审批卡片，移除 readonly_shell。真实模型、原生语音及用户服务待验。见 `docs/testing/2026-11-18-voice-mcp.md`。

**本轮交付（2026-11-18 BUILD/experimental，0.4.93→0.4.94）**：语音前台提示词与常驻工具减负，领域工具按请求加载，历史源码与工具结果折叠并可按范围核查或分页回读。440 项语音与展示回归通过、2 跳过，实际模型及原生语音时延对照待验。见 `docs/testing/2026-11-17-voice-context-budget-review.md`。

**本轮交付（2026-11-17 BUILD/experimental，0.4.88→0.4.89）**：用户授权增加语音等待回应与优化TTS超时；已接实际播完后10/20秒等待、同轮回应/识别宽限、预生成工具屏障、历史拆段和机器人等待显示，合成读流/排队计时分离及无音频重试/失败保留听取。真实供应商/麦克风与原生播放器待验，新feat-voice-user-response-wait保持false；提示词精简继续暂缓。见 `docs/testing/2026-11-17-voice-user-response-wait.md`。

**本轮修复（2026-11-17 BUILD/FIX，0.4.86→0.4.87）**：基于真实数学语音会话修复静默等待/机器人步骤显示、presentation参数诊断/25秒等待及SVG文字校验；427后端/45前端/13浏览器、UI/Host构建通过。新语音供应商/麦克风、实际原生标题栏和Windows待验，相关passes不变。详见 `docs/testing/2026-11-17-voice-presentation-progress.md`。

**本轮交付（2026-11-16 BUILD/experimental，0.4.84→0.4.85→0.4.86）**：统一动态展示首版完成代码接入，P01契约/模板验收通过；P02–P07有实现但原生/真实模型验收未收口。421后端、39前端、11显式浏览器/契约、UI与Host构建及隔离Mac Tauri探针通过；动态JSXGraph和第二ESM库均无产品内置。下一步在完整加载新UI/Host/sidecar后做真实Agent/麦克风、完整应用重启离线、Windows/外站验收，第三阶段仍planned。见 `docs/testing/2026-11-16-presentation-runtime.md`；features.json为状态真源。

**当前实施授权（2026-11-16 BUILD）**：用户明确按照第二阶段计划实现；先契约模板/隔离，再动态依赖、持久化、Agent和外站。JSXGraph只作为任务触发的运行时资源；原生/真实模型验收独立，既有未完成状态保留。

**历史规划（2026-11-16 PLAN，已获后续实施授权）**：用户采纳统一展示方向，要求第二阶段整体架构/规范规划，并以不内置JSXGraph的按需加载验证可行性。已形成P01–P07切片与页面编写规范，独立浏览器探针通过；本轮未进入产品代码实施。先做P01契约模板与P02原生隔离门槛，随后通用依赖/持久化/Agent闭环；首阶段原生待验及第三阶段不变。见 `docs/design/2026-11-16-presentation-runtime-phase2.md`，具体状态只见features.json。

**默认 Session 阶段**：BUILD（用户于2026-11-16授权执行第二阶段P01–P07；按顺序实施，未过验收不改passes）。

以下为历史交接。

**第一阶段交付（2026-11-12 BUILD/experimental）**：语音结果+Markdown代码已接入并定向验证，396语音全量及最终37定向、45前端、1Host、生产构建与六态Chromium检查通过；独立结果窗口和历史固定版本卡片可用。真实模型/麦克风/原生导出/重启组合待验，feat-voice-results-markdown仍false。第二阶段模板/框架规范、第三阶段白板仍planned；本轮未提前实施，见 `docs/testing/2026-11-12-voice-results-markdown.md`。

**当前授权（2026-11-12 BUILD）**：用户确认语音结果三阶段，当前先实现结果底座+Markdown（feat-voice-results-markdown）；第二阶段HTML/外站须有页面模板、样式框架与交互组件/生成规范指导，第三阶段Excalidraw与语音同步。三项初始false，真实原生语音验收独立；既有待验状态保留。设计见 `docs/design/2026-11-12-voice-result-presentations.md`。

**历史默认 Session 阶段**：BUILD（2026-11-12仅第一阶段）。


**当前范围（2026-11-11 FIX，0.4.70）**：用户报告已完整演示操作并讲解PPT、基本达到期望。本轮只修主Agent自然语音意图提示和长讲稿：工具接收至2000字并按最多120字顺序播放，TTS独立音频预算60秒，失败/中断/未知即停。资源级并行、截图直投视觉模型和坐标适配作为planned后续增强，暂不自动推进；既有功能完整验收条件及passes不变。默认Session阶段FIX，以下为历史交接。证据见 `docs/testing/2026-11-11-mcp-desktop-repair.md`。

**后续增量（2026-11-11 BUILD/experimental）**：0.4.68→0.4.69，安全重试只对用户明确标记的已确认只读无副作用工具启用、总预算内最多一次，指纹/权限变化不继承许可；179后端/52前端、UI/Rust/版本检查通过。默认不自动重发，真实MCP/WPS和D02资源级并行、D04多模态与坐标映射、D05/D06尚未完成，六项false。见`docs/testing/2026-11-11-mcp-desktop-repair.md`。

**本轮交付（2026-11-11 BUILD/experimental，部分完成）**：用户授权按通用MCP计划实施。0.4.67→0.4.68：说明确认与旧服务兼容、协议错误/内容留存、按工具权限和一次授权、断线不重放、MCP与语音混合批按序、外部覆盖下语音与运行内视觉识别缓存首版；174后端/51前端、UI生产构建、Rust/版本检查通过。真实macos-use权限配置未迁移；D04直接截图投递/坐标、D06真实非桌面MCP兼容和D05 WPS实演/性能尚未完成，六项passes均false。证据`docs/testing/2026-11-11-mcp-desktop-repair.md`。

**本轮默认 Session 阶段**：BUILD（继续D02/D04、D06、D05；以下为历史交接）。

**本轮阶段（2026-11-11 PLAN，用户修订通用性）**：通用MCP接入修复与兼容规划。D01说明/结果、D02依赖调度/授权/恢复为通用机制，D03为应用级讲解、D04为显式能力适配；每阶段先过D06兼容回归，D06全通过后做D05 WPS专项验收。WPS仅样例，通用层不得写应用逻辑、统一串行或强制视觉/语音；保留非桌面并行、授权与故障隔离。仅规划未实施，计划见`docs/design/2026-11-11-mcp-desktop-repair-plan.md`，六项状态以features.json为准；原有待验项保留。

**本轮默认 Session 阶段**：PLAN（以下默认阶段字段为原阶段交接记录）。

**当前授权（2026-11-09 BUILD，语音项目切换）**：用户确认接入语音专用switch_project，Host核验已登记项目目录，语音会话独立保存选择并统一文件/检索/Shell范围、加载项目规则；沿原审批、不改变UI/B-A绑定。feat-voice-project-selection初始false，真实模型原生语音验收独立。见`.harness/registry/decisions/2026-11-09-voice-project-selection.md`。

**该增量交付（experimental，0.4.66）**：语音switch_project已接入，选择跨轮保持；失败不污染原选择，目录变化拒绝静默改根，旧文件查询失效且全局查询保持，Shell审批范围固定。386语音/7Host/18版本测试通过，前端类型及生产构建通过。真实模型/原生语音待完整加载新Host/sidecar后验收，feature保持false，见`docs/testing/2026-11-09-voice-project-selection.md`。

**最新授权与交付（2026-11-07 BUILD，0.4.50，experimental）**：按用户要求保留机器人自身精简工具，取消12次/12轮/90秒/累计1200字及会话128查询累计限制；提示词要求长任务在阶段完成、阻碍及耗时操作前适时speak_text说明真实进展。去除预算转B提议，显式B桥保持；每段120字/120秒、播放确认、导航回执、插话停止保留。不是全量主ReAct或新后台Agent，覆盖下方旧预算约束；真实模型/麦克风长演示和旧真实TTS尾部等待待验，feature仍false。见 `docs/testing/2026-11-07-robot-long-turn.md`。

**最新修复（2026-11-06 FIX，0.4.43）**：用户0.4.42半句停播已通过实际日志与独立WKWebView/真实HTTP/静音PCM复现，原读取网络与播放背压耦合导致音频尾部/结束回执等待停滞。现改持续有界预读、顺序播放与取消清理；原生8秒播完ack及2秒插话通过，178前端/10后端工具通过。12次/90秒、模型/B/导航和UI组件不改；真实讲解仍待用户重载复测，feature false。证据 `docs/testing/2026-11-06-voice-http-playback-stall.md`。

**当前授权（2026-11-06 BUILD，机器人主动语音试接）**：用户确认先将speak_text适配到机器人自身精简ReAct，验证短程逐页演示。复用原TTS/PCM与插话，增加实际播完反馈；保持12次调用/12轮/90秒/1200字，不接全量主工具、不新建后台Agent。feat-robot-speech-tool初始false，设计 `docs/design/2026-11-06-robot-speech-tool-feasibility.md`。

**本次交付（experimental，0.4.42）**：机器人自身主动讲解与实际播完ack已接通，导航先核对completed、语音不完整跳过后续；插话/关闭/回执失效不继续。原12调用/12轮/90秒/1200字保留，演示到限提示停下、普通查询的B提议保持。473后端/174前端与类型/UI/debug包、版本检查通过，0.4.41→0.4.42。真实模型/麦克风/独立窗口三页演示待用户完整加载新包验收，feat-robot-speech-tool仍false。见 `docs/testing/2026-11-06-robot-speech-tool.md`。

**当前授权（2026-11-06 BUILD，主Agent语音工具试验）**：用户提出主Agent已能连续操作但缺主动发声，授权试接speak_text工具。复用Host应用动作回执与现有TTS/播放器，等待播放结束后返回，提示模型按页核对/讲解/接续；不重启全量机器人方案、不改12次精简语音循环、不新增后台Agent。真实演示由加载新包后验证。见 `docs/design/2026-11-06-main-agent-speech-tool.md`。

**本次交付（experimental）**：主Agent主动speak_text及播放完成回执已接通；同批按序、打断后不继续后续操作，取消/晚到/重载与幂等沿用既有Host和播放器。463后端/163前端/11Host动作、类型/UI/debug包及版本检查通过，0.4.40→0.4.41。机器人语音循环/UI未改，真实模型和原生连续演示待用户加载新包测试，feat-main-agent-speech-tool仍false。见 `docs/testing/2026-11-06-main-agent-speech-tool.md`。

**当前授权与交付（2026-11-06 FIX，精简回退）**：用户要求撤回本会话长程/full工具与后续等待补丁，恢复首次改造前的精简语音ReAct、12次限制和原异步查询/B桥；仅选择性恢复代码，保留机器人UI、首点响应、拖窗与滚轮独立改动。0.4.39→0.4.40。实验feature仍false并标明已回退，不继续工具按需加载改造。详见 `docs/testing/2026-11-06-voice-lightweight-rollback.md`；实际语音待完整重新加载后测试。

**历史交付（已按用户要求回退，2026-11-06 BUILD）**：前台所有语音回合共享主ReAct/full工具、无12步截断，插话取消旧轮；只让已提交原子工具结算，后台独立任务通过既有B。删除机器人自有后台新建/轻控制分流，保留旧回执只读；原请求书签、公开工具结果/在途句柄跨轮可读，提示词决定解释后继续、换方向和新B任务。不做自动恢复/意图状态机/队列。442后端/123前端语音/26Host会话、TS/UI/debug包与版本检查通过，0.4.36→0.4.37；真实模型/原生语音待用户测试，feat-voice-prompt-led-foreground仍false，第二目标未实施。见 `docs/testing/2026-11-06-prompt-led-foreground.md`。

**历史授权（已被本页精简回退覆盖）**：按用户确认的轻量方向实施前台完整主工具、取消自有后台Agent新建入口、独立后台工作统一B；插话后解释/换方向/继续交给提示词与用户对话。仅补实际工具、取消边界与原请求/真实工具回执跨轮记录，不做自动恢复、意图状态机或前台任务队列。真实模型/麦克风验收独立，旧任务不重放/不擅自取消。见 `docs/design/2026-11-06-prompt-led-foreground-agent.md`。

**历史交付（0.4.35，自有后台方向已被本页当前授权替代）**：机器人自身执行第一阶段代码已交付：主ReAct/full工具、无固定步骤截断、公开过程语音及插话/任务分离，不转交B/A；补充、停止、精确审批、通知幂等与重启中断保留。397后端/123前端语音/26Host会话、TS/UI/debug包与版本检查通过，0.4.34→0.4.35；真实模型/麦克风/长短任务由用户验收，feat-robot-owned-execution仍false，第二目标未实施。见 `docs/testing/2026-11-06-robot-owned-execution.md`。

**历史授权（0.4.35，已被本页最新授权替代）**：实现伙伴机器人自身执行第一阶段：复用主智能体工具和ReAct、取消机器人12步/轮数截断、直接执行开发与测试并适时语音讲解，插话/关闭录音与任务分离，不转交B/A。第二目标PPT/UI演示暂缓，真实长短任务由用户测试；计划 `docs/design/2026-11-06-robot-owned-execution.md`，验收见 feat-robot-owned-execution。

**当前增量交付（2026-11-04 BUILD，experimental）**：B定时/事件推进已共用主ReAct，移除独立模型循环；新增目标查询、A/B原始公开过程读取、计划/验收和持久下一步工具，复用原事务/检查点/调度。412伙伴/10实际Rust桥/896前端与类型、18版本测试通过；全sidecar2179通过，5项因缺z3/沙箱Chromium失败。0.4.19→0.4.20；真实模型/原生重载/长跑未验，feat-companion-shared-react仍false，未恢复真实目标。证据 `docs/testing/2026-11-04-companion-shared-react.md`。下一步加载新Host/sidecar/UI，以独立授权目标验证自然澄清/派单、接续/重启及并行分支验收。

**R04交付（2026-11-03 BUILD，experimental）**：每目标A默认最大6，设置→模型与智能体中可调，B单节点决定/独立A跨轮并行；事务准入与受限只读能力、独立验收/暂停/失败归属及等待模型容量显示已接通。478伙伴/8实际桥/16Rust/78前端、类型/UI构建及Host编译通过；95629ab，0.4.15→0.4.16。共享provider容量保持，6不是六个模型同时执行保证；未启动/恢复真实目标，真实模型/原生多任务与跨项目工作区别名/整机资源组合未验，R04仍false。证据 `docs/testing/2026-11-03-companion-parallel-capacity.md`；后续先加载新Host/sidecar/UI做单目标多分支原生验收，再进入R05既有监督/预算与长跑。

**R04范围修订（2026-11-03 DESIGN，planned）**：用户确认每目标最大并发A任务数默认6、设置可调、B自主选择实际并发量。替代此前“双A/总量仍2”的R04计划，复用共享服务容量/公平队列；程序原子准入和资源冲突校验，调低设置不取消在途任务。按设置/准入→多分支派单验收→竞态与原生验证推进；功能仍false，运行代码未改。见 `docs/design/2026-11-03-companion-runtime-refactor-plan.md` 的R04容量语义。

**R03交付（2026-11-03 experimental）**：核心指南4287→486字符，按typed职责/专题装配，生产派发/调查统一next_task决定，原入口提交并继承节点标准；背景资料持久引用回读，权威/用户要求/必要原文保留。450伙伴+8实际Rust桥+21前端及TS/UI构建、版本检查通过；0.4.14→0.4.15。离线组合输入明显缩小，真实模型接续/成本/时延未实测，R03 passes=false。未重启/恢复真实目标，R04保持待推进。证据 `docs/testing/2026-11-03-companion-purpose-context.md`。

**R01/R02交付（2026-11-03 implemented基础）**：共享决策类型与单事务目标运行快照已接入B输入/状态；当前节点验收/继续/等待集中为原子幂等提交，节点/目标/验收/工作账本/通知同提交，旧控制/版本拒绝。伙伴431 passed，收尾状态/提交19 passed，实际Rust桥8 passed。版本0.4.12→0.4.13→0.4.14。全目标收口等其余写入口仍原实现；R03职责/提示输入与R04独立双A为下一项，R05真实长跑/监督/预算仍待验，不恢复真实目标。证据 `docs/testing/2026-11-03-companion-runtime-contract.md`、`docs/testing/2026-11-03-companion-transition-commit.md`。

**当前阶段（2026-11-03 PLAN → BUILD，用户已授权）**：按 TAOUP 清晰/精简判据推进伙伴主流程收敛：R01统一目标运行契约→R02原子幂等提交→R03职责与提示输入→R04同目标独立双A→R05复用既有长跑/监督/预算验收。先R01再R02，不新增状态真源或框架，总A容量先保持2。计划 `docs/design/2026-11-03-companion-runtime-refactor-plan.md`；新增四项初始passes=false，状态以features.json为准。项目内技能直接使用，无需安装副本，不自行恢复真实目标。

**2026-11-03 FIX交接（implemented，真实模型待验）**：用户确认调研效率首片，已修原文送达优先/实际送达审计/未送达不计重复，及新A健康开跑原子等待基线/签发期间新要求不被吞/版本与错误触发。412伙伴回归+8实际桥，截图离线应送达18页6→18且估算<16000。需重载sidecar观察真实模型推进，不恢复目标；不新增feature或改passes，完整职责拆分/结论缓存/旧契约对账仍proposed。见 `docs/testing/2026-11-03-companion-review-delivery-and-pacing.md`。

**当前用户授权增量（2026-11-03 BUILD/FIX，experimental）**：修复异步定时器把B在途验收节点改回evaluating导致review_snapshot_changed的循环；B独立调研审计以只读投影显示在原执行过程折叠面板，包含模型请求、来源读取/片段、决定与失败原因，业务模型上下文继续隔离；后台读取分通道恢复清错、缓存保留、分页与有界并发。新增feat-companion-review-process-visibility，原生完整加载并单目标短测前passes保持false。证据 `docs/testing/2026-11-03-companion-research-trace.md`。

**当前用户授权增量（2026-11-02 BUILD/FIX）**：修复B证据读取纠错、持久验收/节点与跨轮派单一致性，并新增用户B/自驱B/A任务内容标题（feat-companion-content-titles）。逐项验证并保留既有TUI/版本改动，不自动启用真实目标。计划见 `docs/design/2026-11-02-companion-workflow-and-titles.md`。

**该增量代码交付（experimental）**：401后端（含8实际桥）/54前端/25Host及TS/UI生产构建通过；复审引用纠错、持久验收/核验退回、原子稳定派单与尝试关联、三类内容标题和Host改名/刷新保护已实施。需完整加载Host/sidecar/UI验原生单目标闭环及真实标题质量；不按旧正文猜测改绑任务，不恢复已停止目标，features以原生验收为准。证据见 `docs/testing/2026-11-02-companion-workflow-and-titles.md`。

**当前阶段（2026-11-01 PLAN → BUILD）**：用户已授权拆分并开始实施事件记忆与总体记忆。计划见 `docs/design/2026-11-01-event-memory-plan.md`；按M01事件账本/回读→M02持续记录→M03检索→M04概览/上下文→M05设置→M06历史回填逐项推进。默认BUILD，本次先完成M01。总体约1000–2000字，历史仅供参考、按需查细节、不影响无关操作；所有验收以features.json为准。

**品牌后缀与版本管理（2026-11-02 BUILD）**：用户口径是「项目名保持 Trilobite，界面徽标后缀 `OS` → `SA`；**Super Agent System / 超级智能体系统** 只是系统定位描述，不替换产品名」。已交付：根 `version.json` 三段真源（架构 0 / 产品 4 / 迭代 6）、`scripts/version.mjs` 的 show/sync/check/bump 与派生同步（两份 package.json、tauri.conf.json、Cargo.toml、pyproject.toml、`ui/src/generated/version.ts`）、`release_version.py` 真源优先、标题栏「Trilobite SA <版本>」与关于页三段分解改读编译期常量（不再显示「版本未知」）、页面/窗口/菜单显示名统一 Trilobite。首轮曾误把品牌名整体改成 SAS，0.4.6 已按澄清还原。证据：18 项版本单测、tsc、`vitest`、`vite build`、`cargo check` 通过，i18n zh/en 键一致；`feat-brand-sa-suffix` 与 `feat-version-source-of-truth` 因真机目视未做，passes 保持 false，见 `docs/testing/2026-11-02-brand-sa-and-version.md`。内部标识（产品名、crate 名、identifier、数据目录）保持 Trilobite 不变。

**M01交付（基础模块）**：新增SQLite事件账本、原子批次/版本冲突/幂等、来源/角色/未知时间/范围、只读普通对话/B-A/旧记忆原文回查及删除墓碑；29新增/61组合通过。M01已验收，应用自动记录、向量检索、概览上下文、设置和真实回填仍planned，下一步M02。证据 `docs/testing/2026-11-01-event-memory-m01.md`；未操作真实数据或目标。

**M06历史回填（2026-11-01 BUILD）**：按用户提醒补齐 M06（0d4448b）：六类来源盘点（主对话/伙伴/项目账本/运行事件/旧记忆标 removed/语音）、主对话按会话切段回填、幂等续跑（已入账含墓碑即跳过）、pause/resume、dry_run、partial 报告、收尾追平索引与总体记忆；端点 status/start/pause。测试 6 项、事件记忆全套 101 passed。**未在真实历史上执行全量回填、未做抽样真实查询，M06 验收未通过（features.passes 保持 false）**；设置页回填入口未做。

**旧记忆模式移除（2026-11-01 BUILD）**：按用户要求删除「Agent 记忆」（偏好/事实条目 + remember/recall 工具 + `/memory/user` 端点 + 主聊天注入 + 设置页区块 + TUI `/memory` + 语音 recall），系统提示同步去掉工具指引。记忆统一由事件层承担；保留 AgentExperienceStore（运行经验）与 `event_sources.legacy` 只读回读（已无写入方），磁盘旧数据文件未删除。定向188项、UI `npm run build` 通过。

**M02–M05交付（2026-11-01 BUILD）**：按用户要求把M02持续记录、M03检索、M04概览/上下文、M05设置页一并实现并提交（15cf61f / cd940b9 / 45a7cd7 / 0d6521a）：五类来源扫描器与持久游标/可恢复队列（首次启动不回填历史）、独立LanceDB投影与先范围过滤的关键词+语义检索及三只读工具、按可信范围分片的周期总体记忆（≤2000字符/水位/版本/删除即失效）与主聊天全档位+语音注入、设置页事件记忆总览与明细。定向90项、UI `npm run build` 通过；真实模型抽取、真实嵌入、桌面显示与M06历史回填未验证，`features.json` 四项据自动化证据置true，运行时验收须在真实环境复核。证据 `docs/testing/2026-11-01-event-memory-m02-m05.md`。

**保留交接**：此前B独立复审、伙伴与语音功能及原生待验项均保持原状态；本轮不启动/恢复真实B目标。真实历史回填在记录/检索/展示基础验证后执行，不能把未保存的旧数据编造成事件。

**当前用户授权增量（2026-11-01 BUILD）**：按已讨论方案实施B独立复审上下文/调查审计与任务简报交接，复用同一模型及现有调度/版本/权限/账本，保留证据按需回读和等待语义。新增 `feat-companion-isolated-review-context`，原生真实模型验证前保持false；不启动或恢复真实目标。此前语音与伙伴待验项保留。

**该增量交付（experimental）**：独立有界复审、增量资料/最终简报接续、任务/事实/验收/引用/有效版本交接、原文与审计只读工具已接入；A状态/派发复审复用，暂停/新要求/过期交接保留门控。新增20专项、伙伴组合361及单独8实际工具桥、最终70针对性通过。完整加载新sidecar后单目标真实模型短测，验证总成本/正确推进，功能仍false；见 `docs/testing/2026-11-01-companion-isolated-review-context.md`。

**阶段**：实时语音工具与 B 调度增量（2026-10-29 BUILD；伙伴原计划保留）。
**目标**：分离插话与工具取消，接入有界ReAct只读查询、同源上下文/记忆、异步B委托与非抢话结果回报，保持现有日常语音可用。
**默认 Session 阶段**：BUILD。
**本次计划**：`docs/design/2026-10-29-voice-tools-and-b-orchestration.md`；用户已授权并实施阶段1及阶段2首版（V01–V04 experimental）；V05按用户要求接入阶段3所需12种只读资料/上下文/记忆工具（首版experimental），V06/V07语音独立委托、用户控制及空闲通知首版已接入（experimental），V08原生组合待用户参与验收。状态以features.json为准，不因代码交付而标完成。
**阶段1交付（14:00历史记录，experimental）**：V01独立async查询/元数据恢复、V02语音session/轮次与插话取消分离已接线；138后端/97前端、TS及生产构建通过，真实子进程清理和路由竞态有证据。当时剩余的实际工具/worker已由下方阶段2补入，原生组合仍待验，V01/V02保持false；见 `docs/testing/2026-10-29-voice-tool-lifecycle.md`。
**阶段2交付（experimental）**：V03目录/文件/网络/时间及固定只读Git/pwd worker、V04短程结构化ReAct与查询回执/慢任务续答已接入。178后端/98前端、TS及生产构建通过；真实文件/Git/进程子树回收有证据，模型/网络供应商用替身，原生组合待完整重启短测。所有passes保持原值；下一步先按 `docs/testing/2026-10-29-voice-readonly-react.md` 验证当前项目查询与插话，再做V05同源记忆；B入口仍待V06。

**阶段2联网增量（experimental）**：用户仅选择fetch_webpage/playwright_browse/fetch_json，已复用至独立语音worker，未接新闻/A2UI预览。150后端、真实公开网页/Chromium/JSON冒烟通过，原生模型/语音组合待重启；见 `docs/testing/2026-10-29-voice-web-readers.md`，features不变。

**阶段3范围（2026-10-29 BUILD）**：按用户要求选择PDF/Word/XLSX/PPTX、当前应用/项目脱敏配置、工作区已有语义索引、已注册ZIM知识库、当前项目长期记忆及历史检索/命中原文回读、受限计算器。独立查询生命周期保留，不接记忆写入、视觉/数据库/日志、B身份或结构化项目任务工具；后者需要可信会话绑定另行桥接。202后端组合通过；完整目标/结构化项目上下文及原生验收待补，V05保持false。见 `docs/testing/2026-10-29-voice-context-memory.md`。

**阶段3应用操作增量（experimental）**：用户授权接齐5项应用工具；新增应用状态和三类导航，配置感知不再要求项目。复用Host动作/回执/审计，按实际工作区projectId固定文件打开、未保存/过期/切换保护、同意图与在途提交去重，插话不回滚已提交操作。200后端/30前端/10Rust及TS/生产UI/Host构建通过，原生语音导航待完整重启，新增feat-voice-app-control保持false；见 `docs/testing/2026-10-29-voice-app-control.md`。

**2026-10-30用户纠正/FIX（experimental）**：机器人历史不限定项目，默认跨全部项目和未绑定对话，无Host/项目依赖；保留命中句柄与来源，项目切换不使全局历史失效。修mixed窗口误过滤及大历史静默跳过；203后端和真实本机5命中（含未绑定/不同项目）及原文回读通过。重启sidecar后原生语音短测，passes不变，文件范围/B账本原边界保留；见 `docs/testing/2026-10-30-voice-global-history.md`。此条覆盖上方旧历史范围描述。

**阶段4首版（2026-10-30 BUILD，experimental）**：已接list_projects、b_delegate/b_task_status/b_followup/b_task_control；Host独立语音委托会话及共用用户入口、持久幂等回执/晚创建task映射、原用户暂停恢复及revision、B公开回复空闲播报/播放ack/重连不重播。范围为语音委托，不接管已有自驱目标；补充交B核对，已有A任务才可控制，不假报整个B调查轮已停。自动检查及UI/Host构建通过，V06/V07仍false，V08待真实麦克风/模型/B-A验收；完整重启最新Host/sidecar/UI后按`docs/testing/2026-10-30-voice-b-orchestration.md`组合步骤测试。未启停真实任务/目标，未改并行外观。

## 伙伴原计划与并行工作交接

以下为此前伙伴计划及验收记录；本次语音增量不宣称其完成，不改变真实目标启停、现有审批或其他未提交代码。
**经理职责增量（2026-10-28，BUILD/FIX / experimental）**：用户授权B自行决定授权内普通推进事项，选择最佳非破坏性方案；已统一普通对话/目标/复审/流程职责，真实用户要求独立保留、B决定记账、旧方法可有据修订，节点验收后接续。现有暂停/权限/重大方向边界不变；310自动通过/8工具桥跳过，原生短测待验证、features不变。见 `docs/testing/2026-10-28-companion-manager-decisions.md`。
**当前计划**：`docs/design/2026-10-25-companion-replanned-delivery.md`。按用户确认的五阶段推进：一R01–R03执行基础；二R04/R05自身改进；三R06–R08沉淀/接续/交互；四R09/R10监督预算；五R11组合长跑。各阶段均做短程验证。
**当前授权增量（2026-10-28，BUILD）**：先补B→A及时派发，默认A执行、B调查/验收并保留完整工具；C独立验证仅记录为deferred扩展。本轮按 `docs/design/2026-10-28-companion-delegation-delivery.md` 实施，`feat-companion-timely-delegation` 在原生闭环验收前保持false。
**该增量交付（experimental）**：节点默认A、明确节点在B重执行前投递、调查中可调用companion_task_dispatch，成功交接即结束B自主轮；工具权限保留，A结果复用证据验收。后端207/界面38及TS生产构建通过；下一步重启sidecar、加载最新UI，仅启用一个目标验证实际模型的B派发/A执行/并行对话/B验收，见 `docs/testing/2026-10-28-companion-timely-delegation.md`。
**暂停接续修复（2026-10-28，experimental）**：已补A暂停状态同步、用户/B暂停来源与运行管理、恢复简报及有界B复审；明确节点现在先复审再及时派发，A运行中可限频监督。用户暂停需点A继续，不由B自动覆盖；旧结论写入核对任务版本。后端293/实际工具桥8/前端54及生产构建通过，真实目标未被启停或重放；下一步按 `docs/testing/2026-10-28-companion-resume-review.md` 重启sidecar/刷新UI单目标短测，features保持false。
**最近交付**：第二阶段R04完整提案/方案与执行分离已接通，R05首版Host隔离工作树/父版与候选固定专项评测/独立应用决定/限定应用回退/停止与重启核对已交付（experimental）。Python组合297/追加专项49、Rust伙伴28、实际Python与UI隔离评测、伙伴UI73、TS/生产/Host构建通过。证据见`docs/testing/2026-10-25-companion-r05-source-variants.md`。
**下一项**：先完整重启并进行单目标启停原生短测（2026-10-26补充；各目标单独启用，旧active首次迁移停止且保留历史，见`docs/testing/2026-10-26-companion-per-goal-activation.md`）；再继续第二阶段验收。完整重启最新Host与sidecar，用户参与第二阶段原生短测：完整方案→同意方案→隔离验证→批准应用、拒绝/调整、进度询问、回退与重启不重复。R05首版仅macOS已有单文件，原生验收未满足，passes=false；之后按用户指令进入第三阶段R06–R08，旧C05/I02等仍等R09/R11完整验收。
**最新修复**：用户反馈流程/账本工具重复失败，已补显式schema、按操作必填/长度、完整流程结构及精确错误；专项37/组合289通过。重启sidecar后可继续原目标观察纠错行为，见`docs/testing/2026-10-25-companion-tool-contract-fix.md`；未改变阶段或feature状态。

**用户授权调整（2026-10-27）**：user目标且file_write=allow的常规开发改为直接读改测，不再逐文件提案/隔离/批准应用；旧自动技术待办归档且不自动启用已停止目标。系统默认自身改进及显式ask/deny继续原流程，宿主/监督保护区保留。Python含实际工具桥184、Rust伙伴34/3ignored及Host构建通过；先完整重启并仅启用TUI用户目标原生续测，见`docs/testing/2026-10-27-companion-user-development-writes.md`。此调整优先于上方泛化的隔离续测要求，R05等features不变。
**历史任务处理**：C01–C04保留核心能力并补验收；C02父项目固定方案、C06固定三列布局不再作为当前实现要求，分别由任务作用域和目标会话/A浮层替代；C05仍需动作前版本/停止/对账；C07与I08合入R11。旧feature原文和未满足false保留，不把新计划当作完成。
**继续复用**：I01目标阶段、I04公平调度、每目标会话与通用I05–I07第一版已实施；通用账本/流程模板不等于来源专用流水线或可执行产物晋升。自身隔离实施、受限执行和原生长跑仍须实际验收。

## 当前用户授权增量：流式语音对谈（2026-10-26）

用户授权先打通独立ASR＋文本LLM＋TTS对谈及插话取消，复用设置回声自检证据；本轮不接B任务/完整历史和项目记忆。`feat-voice-streaming-dialogue` 单独跟踪，原生听感未确认前保持false，不覆盖伙伴原计划。实现与短测见 `docs/testing/2026-10-26-streaming-voice-dialogue.md`。

**R05故障修复（2026-10-27）**：旧七列候选表事务迁移为支持attempt的结构，去除plan_id单独唯一限制；存储故障保留真实原因。新增单源码write_file已接隔离评测、独立批准创建和回退删除，仍不支持多文件原子变更；见`docs/testing/2026-10-27-companion-source-unblock.md`。原生目标需完整重启后启用续测，R05保持false。

## 伙伴阶段历史参考

旧实施细节保留在原计划和验收记录中；不再在当前Sprint重复列出已过时的“下一步”。

- C01–C07原始需求与2026-10-19复核：`docs/design/2026-09-30-companion-three-party-implementation-plan.md`、`docs/design/2026-10-19-companion-three-party-rebaseline.md`。
- 多目标/独立会话/公平调度：`docs/testing/2026-10-22-companion-goal-loop.md`、`docs/testing/2026-10-23-companion-goal-conversations.md`、`docs/testing/2026-10-23-companion-i04-scheduling.md`。
- 通用账本与目标流程：`docs/testing/2026-10-24-companion-ledger-procedures.md`。
- 上轮缺口复盘：`.harness/registry/decisions/retro-2026-10-24-companion-gap-review.md`；当前续办映射以2026-10-25计划为准。

## 浏览器阶段交接记录

**Tbrowser 启动恢复（2026-10-16，experimental）**：新增独立首页与设置，默认恢复未关闭标签顺序及激活位置，可改为每次新标签页；本机 Profile 原子会话文件，明确区分退出整窗与关闭单标签。56 Rust、8 JS、五轮重启/异常退出/末标签/设置反馈及自动收起原生回归通过，已重打包。恢复只重载 URL；Windows 及跨站真实业务验收不由本增量替代，features 不变。见 `docs/testing/2026-10-16-tbrowser-session.md`。

**CEF 控制呈现（2026-10-16，experimental）**：页面全宽；浏览器内对话右栏改为地址栏右侧状态按钮和系统原生菜单，任务经主 Agent 发起。原 Overlay 会造成整窗点击失效，已移除；用户确认菜单/点击/拖窗正常，见 `docs/testing/2026-10-16-cef-native-menu-input.md`。激活标签新增外展大圆弧与白色导航栏融合；六标签首/中/末激活、宽窄窗口、保页/关闭回归通过。features 不变。

**CDP 增量（2026-10-15，experimental）**：macOS 可见浏览器已默认改为 Trilobite 启动独立系统 Chrome + 专用持久 Profile + 后附着 CDP；研究 Agent 的 `visible_browser` 契约、人工接管与 H4 门禁不变。旧 Playwright 直接启动路径可通过环境变量回退；Windows 暂沿用旧路径。两后端虚构站点有头回归 8 passed，相关定向回归 47 passed / 3 skipped；Ozon 账号后台、实机主应用与 Windows 尚未验收，H1–H5 `passes` 不变。见 `docs/testing/2026-10-15-visible-browser-cdp.md`。

**浏览器发行版试用（2026-10-15，experimental）**：用户暂缓独立安装，先用 Playwright 驱动系统现有 Chrome。macOS 默认 Chrome Stable + 独立 `chrome-profiles/`，本地有头协作/H4 回归 12 passed；Windows 暂沿用原运行时。Ozon 真实站点仍待用户重启后验证，H5 保持 false。见 `docs/testing/2026-10-15-visible-browser-system-chrome.md`。

**最新增量（2026-10-15，BUILD / experimental）**：用户实测 H1–H3 无大问题，要求浏览器工具卡片显示意图并推进 H4。意图字段/按动作备用摘要已实现；H4 SQLite 检查点、修订版本、未知外部动作登记与核对、重启/交还后重新观察门、待核对期间 Agent 点击/填写/脚本拒绝已实现。虚构有头夹具模拟一次提交后回执丢失与重启，提交计数未增加；真实 Tauri/模型与交易授权/幂等仍未验收，`feat-headed-browser-*` 均保持 false。见 `docs/testing/2026-10-15-headed-browser-h4.md`。

**新路线（2026-10-14，BUILD / experimental）**：用户确认拆分并开始“research_agent + 可见 Playwright Chromium”路线。H1–H3 见 `docs/design/2026-10-14-headed-browser-implementation-plan.md`，正在实施 sidecar 会话、Agent 工具与主聊天人工交接。H4 checkpoint / H5 真实电商站点另行验收。允许首轮页面 JavaScript；它尚不能可靠技术性阻止敏感读取或交易脚本，真实账户/交易前须补授权与专项验证。CEF 原型保留。`feat-headed-browser-*` 均保持 `passes=false` 直至各自标准满足。

**本轮实现（2026-10-14 13:26，experimental）**：浏览器最小操作闭环（REQ-92）——宿主自有有界循环（感知元素 → 单步模型 → click/type/scroll → 读结果，≤8 步）+「我来操作 / 交还给 Agent」+「立即停止」。三层门禁：sidecar `browser_operate` 无工具操作员模式、宿主 `act|final` 严格解析、CEF renderer 动作与元素清单权威校验（`parse_page_action` / `validate_inventory`）。证据：CEF 19+2、node 7、宿主 browser_chat 11、sidecar 1152 passed（2 项既有无关失败）；真机与真实模型闭环待用户验收，`feat-browser-agent-adapter` / `feat-browser-control-privacy` 仍 `passes=false`。见 `docs/design/2026-10-14-browser-operate-loop.md`、`docs/testing/2026-10-14-browser-operate-loop.md`。

**本轮实现（2026-10-14，experimental）**：CEF 右侧真实对话、私有管道、现有 chat run/SSE/cancel、逐条附带当前页与隐私/导航失效门已实现；62 项自动测试与隔离原生真实模型/停止/表单拒绝/最小窗口有证据，最新关闭 exit 0。正式入口完整重启后的新 `browser_readonly` 模式和退出压力仍待验，`feat-browser-chat-readonly` false；自动操作未开放。见 `docs/testing/2026-10-14-browser-chat-readonly.md`。

**最新授权（2026-10-14）**：用户确认手动浏览与样式无大问题，小问题延后；开始真实右侧对话 + 按需当前页感知。BUILD范围见 `docs/design/2026-10-14-browser-chat-readonly.md`：私有父子管道、现有chat run/停止、一次性附页、宿主隐私/导航失效门；不开放自动点击/输入或通用JS。旧C0/隐藏复用/Windows门槛保持独立，不据用户浏览反馈宣称全部验收。

**最新增量（2026-10-13，优先于下方历史限制）**：用户批准直接实施仅手动浏览版视觉改造，右侧“对话优先，过程折叠”，未来功能只静态预留。CEF 工具栏/360px 右栏及固定输入区已实现 experimental；10 项测试、原生普通/最小尺寸与导航回归通过。Agent/发送/接管/导出未接通，C0 其他门槛及 features passes 不变。见 `docs/testing/2026-10-13-browser-manual-visual.md`。

**当前增量（2026-10-12）**：用户确认开始 C0 独立 CEF 可行性实验；只验证内核与原生交互，不替换现有 WK 入口、不接 Agent。当前 BUILD → VERIFY：macOS 原生实验宿主、显示/粘贴/点击/缩放、虚构 Cookie 重启与退出清理已有证据；另已实机验证左侧网页/右侧固定本地状态视图，右侧独立 no-Cookie context、固定 URL 且无 bridge。6 项测试/构建/Clippy 通过；中文 IME、有效 sandbox、分离边界越权反例/未来 IPC 与 Windows 最小启动待验，`feat-browser-cef-feasibility` 仍 false。C1–C3 尚未授权实施。方案见 `docs/design/2026-10-12-chromium-browser-migration.md`，证据见 `docs/testing/2026-10-12-cef-c0-feasibility.md`。

## 上一浏览器阶段交接（保留历史）

**阶段**：可见协作浏览器 · 手动独立窗口原型（2026-10-10 用户明确开始开发，并收窄首轮范围）
**目标**：在 Trilobite 内置独立窗口中正常手动浏览真实网页；首轮不接入 Agent，不做自动接管或选品。
**完成标准**：`feat-browser-manual-prototype` 验收通过；状态只以 `features.json` 为准，编译/单测不能替代原生窗口证据。
**默认 Session 阶段**：BUILD
**本期范围与顺序**：按 `docs/design/2026-10-10-browser-prototype-tasks.md` 的 B01 实施；B02–B05 只作后续依赖计划，本轮不开放。macOS 优先，Windows 随后另做适配和验收。
**上一阶段交接**：A2UI 未收口项保留 passes=false；本次按用户请求优先开发浏览器原型，不宣称 A2UI 或更早 Sprint 完成。下方为原 A2UI 阶段的历史元数据与交接，不覆盖本段当前目标。

## 上一阶段交接（A2UI，历史元数据）

> 由 HARNESS_SETUP 初始化时填写。阶段切换时人工更新。

**阶段**：Agent 实时生成界面（A2UI 协议 + Material 3 设计语言）（2026-09-30，用户确认设计三处关键决策，并选择**立即归档上一 Sprint 切换**）
**目标**：让智能体在判断"界面比文字更合适"时自动生成 UI——用 A2UI v0.9.1 的 JSON 协议构建界面，前端自建 React 渲染器 + 自研 M3 catalog（不引入 `@material/web`），设计语言基于 M3 并以 surface 级主题包实现"内容主题 ↔ 视觉风格"自适应；交互先做 L0 展示 / L1 本地 / L2 提交型，L3 持续协作型本轮不做。
**完成标准**：按 `docs/design/2026-09-30-agent-generated-ui-a2ui-m3.md` 的 I1–I7 及 `docs/design/2026-10-01-a2ui-visual-quality-plan.md` 的视觉质量增量验收（I6 = L3 已 `deferred`）；`features.json` 中所有非 deferred 的 `feat-a2ui-*` 均 `passes=true` 才算完成，完成状态**只以 `features.json` 为准**；非法 JSON 不得进入 UI、UI 失败不得阻塞文本回答、真机闭环须有真实窗口证据（不以 mock 代替实机验收）。
**默认 Session 阶段**：BUILD
**本期范围**：契约基座（catalog schema + 双校验 + `render_ui` 工具 + `ui_surface` 事件 + 能力开关）→ 前端渲染最小闭环（10 个核心组件 + L0/L1）→ L2 提交型交互（可见操作记录 + revision 门控 + 幂等）→ 主题包与内容自适应（10 个语义主题包，构建期 HCT 派生 + 对比度校验）→ 表达性令牌与富组件 → 收口验收。**明确不做**：L3 持续协作型（`feat-a2ui-l3-continuous` 为 deferred）、`@material/web`、Agent 自由写 CSS/HTML、界面自带授权。沿用人工工具审批，UI 不是授权旁路。
**实施顺序与依赖**：`feat-a2ui-contract` → `feat-a2ui-renderer-core` →（`feat-a2ui-action-l2` ｜ `feat-a2ui-theme-packs` → `feat-a2ui-expressive-tokens`）→ `feat-a2ui-verify`。2026-10-01 用户确认的视觉质量补充：先固定真机基线，再做 `feat-a2ui-composition-quality`（构图）和 `feat-a2ui-surface-hierarchy`（标题/排版）；用户复测后增加 `feat-a2ui-news-rich-items`（逐条摘要/来源/时间/原文/配图及栏目分区），三项均须真实模型与窗口验收。最新优先级：按 `docs/design/2026-10-01-a2ui-visual-quality-plan.md` 第 8 节，先完成同内容主题对照与字体、文字色、背景、形状/间距、品牌色的成套视觉配方，再推进其余主题回归与 V5 总验收；新闻双列细节暂列回归项。受控自适应布局 V3 需前述对照证据证明必要后再排入。L2 仍按独立功能项推进，既有依赖关系不变。
**视觉阶段最新验收反馈（2026-10-01）**：用户确认 V0、V1、V2、V4 人工测试无明显问题，V3 现有布局此前已测；不再将这些人工观感项列为待用户重复测试。`feat-a2ui-visual-baseline`、`feat-a2ui-surface-hierarchy`、`feat-a2ui-theme-packs` 已满足各自验收并置 `passes=true`。V1 的三场景各 3 次留档、新闻原文/配图真实性、L2 与 V5 全链路仍按独立功能项核对；状态以 `features.json` 为准。
**上一 Sprint 交接（伙伴三方对话与三列工作台，未收口·用户决定暂停）**：用户 2026-09-30 选择"先切换 Sprint 做 Agent 生成界面，后续再切回来"。切换时该 Sprint 的 12 项 `feat-companion-*` 中 4 项 `passes=true`、8 项 `passes=false`（含 P0 的执行 lane、B 路由、A/B 往返、插话控制、三列界面与收口验收，具体以 `features.json` 为准）；**未收口原因是排期切换，不是验收失败**，不得因本次切换宣称通过。切回时从 `features.json` 中 `feat-companion-*` 的 `passes=false` 项与 `docs/design/2026-09-30-companion-three-party-implementation-plan.md` 的 C01–C07 继续；B 的长期自主驱动欲望及无用户输入时的新目标生成仍延后设计与排期。**切回触发**：本 Sprint 的 `feat-a2ui-*` 全部通过，或用户明确要求切换。
**上一 Sprint 交接（Windows，未收口）**：原 Windows 工具适配完成与未完成状态均保留在 `features.json`；W08 真实相机/主伙伴避让/DPI、W14 macOS/真实 Tauri/干净机器证据及 W09/W10/W13 延期项独立跟进，不能因 Sprint 切换宣称通过。原计划及证据见 `docs/design/2026-09-29-windows-tools-adaptation-plan.md`、`docs/testing/2026-09-29-windows-tools-p1.md`。
**Windows 阶段范围调整（2026-09-29）**：TikZ/LaTeX 导出 W09、视频生成/预览 W10 延期；共享 Hook W13 保持原样，其未提交改动已全部撤回；三项保留 passes=false，综合验收移除 W10/W13 依赖。其余设备/macOS/应用/干净机器证据独立补齐。
**Windows 阶段交接**：W01–W07、W11/W12 已满足单项验收（状态只以 features.json 为准）；路径/可信根、脚本/编码/ignore、下载、真实环境/UA 与文件链接的原生 Windows 组合 385/前端 27 通过、TypeScript 通过。W08 仅设备名称/诊断/取消恢复增量，真实相机/主伙伴避让/DPI 待验；W14 CI 配置已准备，macOS/真实 Tauri/干净机器证据待补；W09/W10/W13 延期，共享 Hook/调用配置已核对无差异。证据见 `docs/testing/2026-09-29-windows-tools-p1.md`，首批见 `docs/testing/2026-09-29-windows-tools-adaptation.md`。后续独立补设备/应用/macOS 实机证据，不触碰共享 Hook；新代码需重新加载，原语音实机状态保留。
**W01 后续修复**：用户截图暴露固定 30 秒不适合构建和超时卡片误报成功；已改为默认 120 秒、`timeout_seconds` 1–600 秒，直接前台受管执行，超时保留日志并发送失败状态。补充原生 217/前端 15 回归通过，含实际 31 秒命令和截图同类后台管道复现；待重启 sidecar，未宣告真实 Cargo/桌面验收。见 `docs/testing/2026-09-29-shell-timeout-fix.md`。
**Windows 阶段授权与排期**：用户曾要求按审计建议拆任务、排优先级并开始适配；计划见 `docs/design/2026-09-29-windows-tools-adaptation-plan.md`，原审计见 `docs/testing/2026-09-29-windows-agent-tools-audit.md`。
**Windows 阶段有效决策**：每命令私有 Job + 启动门；POSIX 保留 session/process group；默认 cmd.exe 与显式 PowerShell；授权复杂语法保守要求确认，内部 worker 固定 UTF-8，文件编辑不整体改换行。详见适配计划。

## 上一阶段交接（语音，保留）

基础闭环见 `docs/testing/2026-09-28-voice-cloud-mvp.md`，执行旁白见 `docs/testing/2026-09-29-agent-live-commentary.md`；真实云端/主伙伴窗口、done 前出声、模型公开旁白生效率、延迟与打断恢复仍须按原验收标准收口。
**当前版本**：v0.1.0（Runtime Foundation + Note 域退场，见 `docs/releases/v0.1.0.md`）
**语音阶段有效决策**：docs/design/2026-09-28-voice-cloud-mvp-and-local.md、docs/design/2026-09-29-agent-live-commentary.md 与 docs/design/2026-09-29-spoken-expression-layer.md。增量为工具轮模型旁白/异步播放，不先新增说话工具。第二阶段 SenseVoice/Kokoro，本期不做。
**本次授权增量**：docs/design/2026-09-29-expressive-agent-commentary.md；实测确认可选标签全部被省略后，加强说旁白时选白名单语气的要求、直接交流正反例、合成演绎指令；增加临时同正文语气试听。代码/回归与人工听感分开验收，不增加逐句 LLM。
**最新授权（优先于上条历史限制）**：用户确认实施 docs/design/2026-09-29-spoken-expression-layer.md；保留语气解析/合成/试听/播放基线，将口语创作转入独立无工具 LLM 上下文，经现有旁白请求异步生成，每条选中的进展增加一次调用。字幕与声音同稿，任务模型只提供公开进展；本次新增 feat-voice-spoken-expression*。
**增量交接**：独立表达代码与后端 184/前端 248 回归、TypeScript/生产 UI/最新 debug 测试包通过；完全退出后打开本仓新包并应用/重启 sidecar，使用 `docs/testing/2026-09-29-spoken-expression-layer.md` 新多步任务，比较口语措辞、同稿字幕、音色响应、额外延迟与主/伙伴打断。feat-voice-spoken-expression 已完成；新表达及既有三项实机验收保持 false。
**实现顺序**：已交付云端代码基线 → 工具轮 commentary 与来源校验 → 有界播放与字幕 → 隔离口语表达 → 当前 DeepSeek/豆包实机验收；新增完成标准见 feat-voice-live-commentary-*。
**现有代码基线**：Tauri/React、Python sidecar、现有 ChatRun 账本与 get_llm()。
**本阶段明确不做**：本地模型、唤醒词、自动发送、声音复刻、全双工；不重写 ReAct 或 Keychain。
**保留约束**：凭据、授权、审计、不可逆外部副作用、监督器和回退边界继续遵守项目不可变安全规则，但不预设新的伙伴内部架构。
**回退记录**：当前 `main` 已直接回到普通对话基线 `f670af78d58f30ffa708d565fa65ed884a3e1bea`；其后的委派实现不再保留在当前分支。
**分支**：`main`（2026-09-29 本次代码交付所在分支）
**上一阶段未收口（暂不阻塞）**：伙伴核心重新定位仍为 Proposed；`feat-companion-chat-mvp-verify`、`feat-opt-context-verify`、`feat-chat-context-usage-meter`、`feat-process-guidance-verify`、`feat-runtime-node-windows` 仍为 passes=false，本阶段不处理。

---

**模块退役（2026-10-08）**：Generation-0 自主层（世界观察）与 OrganismCore（SNN 自驱探索）已整体退役——后端 `sidecar/tlb_agent/autonomy/`、`consult_world`/`open_autonomy_panel` 工具、`/autonomy/*` API 路由、前端自主面板/探索页/观察详情页、宿主 `autonomy.open_panel` action、`torch`+`snntorch` 依赖与 `<数据根>/trilobite-autonomy/` 数据全部移除。伙伴欲望循环不受影响（唯一硬断点 `chat_observer` 的 autonomy import 已先摘除）。详见 `.harness/registry/decisions/2026-10-08-retire-autonomy-and-organism.md`。**注意**：`features.json` 中相关条目因协议禁止删除而保留为 `passes=true`，与现实不一致（见 `constraints.md`）。

---

## 阶段历史

| 阶段 | 完成时间 | 主要产出 |
|------|----------|----------|
| Generation 0 · 工作区文件化 | 2026-09-05 | Vault 全文件浏览、Monaco 编辑、Agent 文件工具与 Rust host 写入 |
| Generation 0 → 1 · 最小自主探索闭环 | 2026-09-08 | 议程/调度/测试传感器/有界观察/Outcome、情境图、网络世界、对话接地、对话式 Plan |
| Runtime Foundation · Phase 0 | 2026-09-10 | 隔离 source runtime：Rust-only Host、随机 UI 端口、源码 sidecar、独立数据目录 |
| Runtime Foundation · Phase 1 | 2026-09-10 | RuntimeInstanceManager、子进程自绑定端口、candidate 副作用隔离、receipt 进程树清理 |
| Runtime Foundation · Phase 2 | 2026-09-10 | 自定义协议加载外部 UI dist、generation 指针、UI-only build 原子切换/回退、移除 broad loopback IPC 授权 |
| Runtime Foundation · Phase 3（首批） | 2026-09-10 | 删除采集/手写/退役图谱/note_operations 遗留链；新建 trilobite-protocol crate（instance/generation schema） |
| Runtime Foundation · Phase 3b | 2026-09-10 | trilobite-runtime/capability/legacy 三个 crate；配置入 runtime；Note 模型+FsStorage 入 legacy；删除 inknote-core/inknote-storage |
| Note 域退场（Workspace 文件语义收口） | 2026-09-11 | 前端迁移到工作区文件语义（quick capture/plan/chat 引用/项目引用/app 路由/回收站）；删除 Note 后端命令、noteStore、types.ts Note 类型、sidecar note 工具与 trilobite-legacy |
| Phase 4 · 发布运行时（Release Runtime） | — | 部分完成：受管 Node/工具链、baseline generation、catalog 已就绪；`feat-release-bundle-verify`、`feat-runtime-node-windows` 阻塞于外部环境，暂停（本阶段不处理） |
| Phase 5 · 自主事件存储与观察详情（Autonomy Event Store） | 2026-09-11 | 事件迁入 SQLite（`events.db`）、保留策略、游标分页 API、全屏观察详情页、`consult_world` 时间范围查询（5 项全部通过） |
| OrganismCore V1 · 可见的 SNN 自驱探索（MVP） | — | **历史方案已归档**：曾完成 Slice A+C；不再作为伙伴智能体的待恢复路线，新设计可独立评估现有代码是否保留或退役 |
| Chat 并行运行 · 跨 conversation 并行与可重连后台运行（Slice A+B） | 2026-09-15 | **完成**：11 项全部通过（stable id / per-conversation store + 应用级 chatRunClient / 授权队列 / sidecar 准入 / Host 历史原子写 / ChatRunSupervisor + SQLite 账本 / 可重放 events API / 断线重连与 interrupted UI）；Slice C 记入 backlog 待评估 |
| 可观测性与统一日志（Observability & Unified Logging） | 2026-09-15 | **完成**：8 项全部通过（JSONL 契约/脱敏/轮转、Host+Sidecar+UI 三层落盘、跨层 run_id 关联、read_logs API 与 Agent 工具、error 日志传感器） |
| 软件工程运行时（Software Engineering Runtime · KISS） | 2026-09-15 | **完成**：9 项全部通过（文档真相源、AGENTS/CLAUDE 分层发现注入、repo 只读探测+建议命令、`read_file` content_hash、`edit_file` expected_hash/stale_revision、`search_files` ignore+regex+glob、`shell_exec` 进程组终止/取消/输出上限、验证提示词、bootstrap 验收） |
| Reasoning / Thinking 流兼容性修复 | 2026-09-28 | **完成**：4 项全部通过（OpenCode DeepSeek 专用适配、canonical reasoning 归一化、provider/protocol adapter registry、raw 流契约 fixtures + GUI 实机冒烟）；OpenCode `deepseek-v4.1-flash` + high 真实 reasoning 持续输出，thought/text/tool 不串流不重复 |


## SNN 用户授权增量（2026-10-18）

默认 BUILD；用户要求运行时持续学习及设置内独立状态面板，优先在既有取证旁路上实现监督式学习与可追踪晋升/回退。代码实现为 experimental，真实场景由用户测试；验收状态见 feat-snn-continuous-learning-verify / feat-snn-learning-panel-verify。神经元扩容 feat-snn-topology-evolution 仅 planned，本轮保持 64；不改变现有浏览器未收口项和监督器边界。方案见 docs/design/2026-10-18-snn-continuous-learning.md。
