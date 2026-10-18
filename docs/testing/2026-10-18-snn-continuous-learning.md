# SNN 持续学习与状态面板验证

状态：核心闭环与面板 implemented / experimental；真实场景的纠正适应与跨重启保持待用户验收，features 仍 false。神经元自动扩容 planned，当前 64 不变。

## 实现与边界

- 设置 → SNN 学习，用户明确选择此入口。显示 64 个脉冲神经元、256 输入特征、初始 52 条离线示范、在线示范/训练尝试/晋升/活动模型新增习惯、代数、最近 30 条工具轨迹与 20 条训练记录。
- 成功完成的用户绑定项目只读任务，且 SNN 未预先执行取证时，才采集完整大模型示范；不将 SNN 自己的动作当老师，不额外请求模型。失败、取消、包含其他工具、候选集无法表达或读取范围不等价的轨迹不采集。大模型执行成功不等于用户确认正确，UI 明示其来源与局限。
- 只更新 readout/input/recurrent 权重，不修改监督器、评测门槛或工具权限。独立线程串行训练，新示范重复 8 轮并回放旧样本；运行中的聊天仍使用启动时的不可变模型快照。
- 新示范全部匹配、初始冻结回放锚点及最近活动 lineage 的已正确步骤无退化，才写 manifest 并事务切换 SQLite 活动模型指针。回放不是独立泛化或永不遗忘证明。
- `<app_data>/snn-learning/learning.db` 保存统计、示范、审计与模型指针，同目录按独立训练 id 保存模型及父版本。路径绝对，不依赖 cwd；初始模型拷贝后不覆盖源 `.build/snn-prefetch/policy.json`。
- 暂停停止采集与新训练，正在训练的候选不能在暂停/回退后晋升；回退恢复父版本并暂停学习。重启将未完成训练标记 interrupted，样本重新入队；继续学习会重排失败样本。旧记录保留，回退后 UI 根据当前 lineage 判定“已启用”。
- 源码开发版安装 `.build/snn-prefetch/train` 与 `evaluate`，与原 `act`/checkpoint 兼容；发布包与 Windows 实机未验证。

## 验证证据

- 后端合并回归 74 passed：SNN 学习/真实 worker/采集/取消、原真实取证、聊天 API、supervisor、模型池、准入、DSML 与并发；含 SNN 学习专项 11 项与取证 8 项。
- Rust 7 项通过（6 单元 + 1 跨进程训练/加载）；新增 evaluate 只读取 checkpoint 和示范，不执行工具、不改权重。
- 前端全量 64 文件 522 项通过；审阅后新增排队文案，面板专项 7 项通过。TypeScript 与生产构建通过。既有 Browserslist、chunk 大小、动态导入警告保留。
- 隔离真实训练：新示范 list_dir → read_file OVERVIEW.md → ready，从 1/3 → 3/3，旧回放 70/70 保留；generation 1 → 2，输入/循环权重改变，checkpoint 再次加载与 lineage 持久一致。摘要见 `experiments/snn-evidence/artifacts/online-learning-supervisor-proof.json`。这是本地夹具，不是正式聊天计数，未复制到用户学习数据库。
- 真实组件明暗/宽窄、空态与多条排队边界截图检查。检测器仅报既有 SettingsPage 的侧栏 border-l-2，未改旧导航。独立 finish reviewer 要求的横向分隔及排队文案两项已修，verdict ship 仅限这两项；documenter 比较确认继承既有视觉系统，未修改 DESIGN/PRODUCT。既有孤立浏览器 brief 与配置 drift 保留。
- 未发起外部模型请求；采集集成使用本地模型替身及真实文件工具。真实项目场景由用户测试。

## 界面证据（本地夹具）

![SNN 学习面板](assets/snn-learning/light-wide.png)

[深色宽屏](assets/snn-learning/dark-wide.png)、[深色窄布局](assets/snn-learning/dark-narrow.png)、[初始空态](assets/snn-learning/empty-narrow.png)、[合成多条排队边界](assets/snn-learning/multi-narrow.png)。所有截图明确标注夹具，不作为正式用户统计。

## 用户测试

在设置页确认“持续学习已开启”、64 个脉冲神经元及组件就绪。对绑定项目提交简单只读任务；SNN 暂缓且尚未取证时，大模型完成的合格示范自动入队。可展开查看学到的动作目标，检查训练结果；匹配已有行为会显示“无需更新”，失败/未通过不计为新习惯。SNN 已自行取证的任务不再生成独立教师样本，所以不是每条消息都会增加学习次数。

获得新习惯后，用同类变体任务观察“SNN 自主发起”是否出现，再重启验证统计、模型版本和行为保持；用暂停/回退核对状态。纠正效果、长期保持及未知场景泛化需另记录实测；扩容须按设计文档另做权重迁移、新旧任务与资源预算实验。
