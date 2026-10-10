# 协作浏览器：最小原型任务计划

- 用户确认：2026-10-10；macOS 优先、Windows 随后，**Trilobite 内置独立窗口**。
- 本轮授权：**只做浏览器显示与手动操作**。不接入 Agent 网页观察/点击/输入，不自动登录，不执行选品或交易。
- 实现状态唯一来源：`.harness/state/features.json`。本文件描述顺序和验收，不另建完成状态表。
- 上位设计：[可见协作浏览器方案](2026-10-10-shared-browser-implementation-plan.md#当前有效修订真实可见的人机协作浏览器)。

## 任务与依赖

| 任务 / feature | 交付物与验收 | 依赖与范围 |
|---|---|---|
| B01 / `feat-browser-manual-prototype` | 主界面打开/复用独立窗口；真实原生网页；地址栏、前进/后退/刷新；原生中文输入/复制粘贴；窗口缩放与隐藏重开保留当前页；错误/弹窗限制可见；外站无宿主命令与插件权限；macOS 实机证据 | **本轮**。单页、人工控制；右侧明确“Agent 尚未接入”。独立数据存储；旧 macOS 不支持时显式提示，不更改应用最低版本 |
| B02 / `feat-browser-control-privacy` | Host 权威输入/观察闸门、控制权版本、撤销与 drain；原生人工输入接管屏障；私密模式阻止所有 Agent 观察旁路；单测和原生屏障证据 | B01；后续阶段，不在本轮开放 Agent |
| B03 / `feat-browser-agent-adapter` | Python 现有 ReAct 经鉴权 Host 调用类型化 observe/navigate/click/fill；同一可见页面；串行与 stale reference；受控测试页人工→Agent→人工闭环 | B02；不开放任意 JS，网页文本不作为授权；P0 失败回来选型，不静默换框架 |
| B04 / `feat-browser-login-resume` | 正确配置的登录 popup/有限标签；专用 profile 重启验证；runs.db HumanTask/checkpoint/suspend/resume 与动作对账；用户实际验证 1688 | B03；不把 SSE 重放当执行恢复，不自动解验证码 |
| B05 / `feat-browser-ecommerce-verify` | 受控搜索/筛选/查看，含来源/时间的候选清单；macOS 发行与安全验收；采购/支付/发信禁止 | B04；Windows WebView2 另做适配/验收任务，不能以 macOS 测试代替 |

## B01 实施边界

采用 Tauri 2.10.3 原生 child WebView，独立可信 React shell + 无权限外站 page。新窗口单实例，关闭先隐藏，重开不丢当前页；应用退出后页面进程随宿主退出。不做多标签、下载管理、popup 或跨重启页恢复；文件上传未验收，不宣称已禁用或可用。页面请求 popup/下载时按回调拒绝并提示（平台有效性仍须实测），不能静默声称登录兼容。

macOS 使用按绝对数据根派生的 WK data store identifier（macOS 14+）；旧系统拒绝创建浏览页并提示限制，不回退到共享默认 Cookie 存储。其他平台先显式不支持，Windows 在后续计划实现，避免虚假跨平台承诺。HTTP/HTTPS 之外的导航，以及 localhost/字面私网地址/宿主 UI 来源均禁止；这不是完整网络沙箱，DNS 重绑定和子资源网络限制不在已验能力中。

外站不能调用应用自定义命令，插件 capability 限定到可信 webview label 而不是整个窗口；拦截外站跳转回可信源。右侧首轮只展示任务边界与后续能力说明，不挂载可执行工具的 AgentPanel，避免在此原型中误触另一浏览器工具。

## 测试矩阵

- Rust：URL/scheme/宿主来源策略、参数范围、调用来源、profile 标识稳定性和数据根隔离。
- React：地址规范化、加载/失败/未支持状态、窗口入口回归；TypeScript + 现有测试 + 生产构建。
- 原生 macOS：打开窗口、网页渲染、地址栏、链接导航、前后退/刷新、中文输入/复制粘贴、缩放、最小化/关闭重开；未授权外站 IPC 拒绝；弹窗限制提示。无实机证据不标 B01 通过。
- 不自动使用用户账号或现有登录数据。1688 的人工登录留待用户明确验证，不能用普通站点加载替代。

## Direction contract

THESIS：真实网页优先，首轮只让用户正常浏览，不用镜像或假的 Agent 操作充当完成。

OWN-WORLD：沿用应用的 `--ink-*` / surface / on-surface 语义色与系统字体、现有图标和按钮尺度；不改变全局视觉系统。

STORY：从主界面打开独立窗口，在地址栏导航；看见“用户操作”与“Agent 尚未接入”，不会误以为网页内容已交给模型。

FIRST VIEWPORT：顶端紧凑浏览器工具栏；左侧真实网页占主体，右侧窄说明区；错误提示置于工具栏下面，不覆盖原生网页。

FORM：用户已指定的左网页右对话结构，首轮右侧为未接入说明；精准原型扩展，无 concept seed/视觉重设计。

FINISH：unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance。本轮不新增品牌世界或 shipping raster；不能实机核验时保留未验收状态。
