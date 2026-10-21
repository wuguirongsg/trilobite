# Android 真机连接与 Agent 操作（需求探索）

状态：proposed / planned。仅讨论，未安装依赖、连接手机或实现控制；未排入 Sprint，features 状态不变。

## 用户诉求

Trilobite 能经 USB 或无线连接 Android 手机，由智能体操作手机中的 APP，执行自动化任务。

## 可行性与建议（待确认）

- ADB 负责设备发现、连接和基础动作。USB 需开启调试并在手机上信任电脑；Android 11+ 可使用无线调试配对，常规同局域网场景先做，不将其视为公网远控。
- UI Automator 提供可用控件结构和元素动作；截图与视觉定位补足无法获得结构的页面。具体桥接实现仍需选型验证，不宣称覆盖所有 APP。
- scrcpy 可用作可见投屏和人工接管入口，不能单独提供智能体的观察、决策和验证闭环。
- 规划闭环：观察截图/控件 → 选择单步动作 → 执行 → 再观察验证 → 完成或停止。
- 建议作为独立 Android 工具接入现有 Python ReAct，Host 管理设备授权、作用域与审计；不阻塞现有 /chat。设备授权独立于项目绑定。

## 建议首轮范围（非已确认验收标准）

单台 Android、USB 优先，支持发现/选择设备、截图/结构、启动 APP、点击/滑动/输入/返回、结果验证和停止。随后复用同一工具接口增加无线配对与断线恢复。中文输入、旋转坐标、自绘界面、厂商限制需实机验证。

用户与 Agent 共用屏幕时需互斥控制；断线、取消或状态不确定时停止，不自动重放发送/购买等外部副作用。既有不可逆操作授权边界继续适用。受保护页面、锁屏、验证码/生物识别遇阻时交给用户。

## 待讨论

首个 APP 和具体任务；手机型号/Android 版本；是否需可见投屏；临时委托还是长期无人值守。

## 调查依据

- https://developer.android.com/tools/adb
- https://developer.android.com/training/testing/other-components/ui-automator
- https://github.com/Genymobile/scrcpy

图谱搜索 android/adb 未发现专用手机控制实现，只返回 Android 图标资源；这不排除通用 shell 临时调用外部工具，但不能据此宣称产品已支持。
