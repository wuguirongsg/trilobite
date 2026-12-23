# 协作应用目录与终端验证

状态：experimental。用户已授权按任务计划开始实现；功能状态以features.json为准。

## T00 目录迁移

- 0.4.161 → 0.4.162。`experiments/cef-browser` → `apps/browser`；源码、资源、锁文件及已有忽略构建产物一起迁移。宿主优先新目录，同时识别旧目录产物；用户数据/profile/二进制名保持原样。
- `cargo test --manifest-path apps/browser/Cargo.toml --locked --offline --no-default-features`：75+2通过。
- `cargo test -p tlb-tauri cef_helper::tests --lib --offline`：7通过；沙箱随机端口绑定不可用，正常本地权限重跑通过。
- `node --test apps/browser/tests/*.test.mjs`：15通过/2失败；从迁移前HEAD提取原始assets/tests到独立临时目录复验，同样两个失败（旧inventory断言缺rect、toolbar state mock缺本地化字典）。本次不修无关基线问题。
- shell构建脚本语法通过；PowerShell未在Windows运行。原生bins在新目录实际编译成功，随后重新运行bundler及codesign --verify --deep --strict通过；没有用迁移前.app代替新源码证据。
- 迁移本身不代表浏览器原有实机功能通过，feat-apps-layout仅对目录迁移置true，浏览器旧验收项不变。

## T01 本地会话内核

0.4.162 → 0.4.163。`apps/terminal`进入根Rust workspace。真实PTY、固定会话ID、输入控制版本、稳定action_id回执、屏幕序号、128KiB输出窗口及关闭清理已接入。

实际macOS测试覆盖读写、resize/退出码、会话隔离、旧Agent输入拒绝/动作重放与不同载荷拒绝、输出背压关闭。发现并修复：macOS中生产者可能卡在满PTY写入，即使发出终止信号也需继续排空输出到EOF才会真正退出。回归保留此场景。

这只验证独立会话内核，不等于可见窗口、SSH、主模型或Windows已验收。

## T02 本地窗口与 T04 工具接入（experimental）

0.4.163 → 0.4.164。`apps/terminal/ui` 为独立pnpm包，由主UI构建独立terminal.html；Tauri独立窗口、二进制Channel、固定输出水位/解析ACK、Tab保留、搜索/缩放、接管/交还及侧栏/菜单入口已接入。终端无聊天面板。终端窗口关闭隐藏，整个宿主退出统一清理。

- 主智能体按需工具包`terminal`：list/observe/send，经现有Host bearer鉴权；无另起shell伪装同会话、抢回人工操作权或自动重试入口。
- 实际macOS隔离原生冒烟回执：`native=true, real_pty=true, renderer=WebGL, tabs=2, same_session=true, inactive_target=true, takeover_fenced=true, screen_cols=117, screen_rows=32, error=''`。使用真实PTY和xterm，模拟Agent写入同一PTY及旧epoch拒绝；没有调用真实模型。
- UI TypeScript及生产构建通过；宿主终端来源门禁单测通过；Python终端/工具包组合18通过；现有前端i18n15通过（西/俄语既有schedule/inbox缺键警告与本改动无关）。
- 原生截图工具无法定位未注册二进制，尝试临时.app后CUA超时/continuation过期；未取得可用原生截图，不把视觉审核标完成。
- 本次未替换或重启用户正在使用的主宿主、未启用自主目标、未连接服务器。原生验证程序不创建AppState、Keychain或主数据库。
- 真实模型任务、完整跨轮/并发任务绑定、手动IME/复制粘贴、Windows、长稳/性能与睡眠唤醒继续待验；SSH保存连接和SFTP后排，相关features保持false。

## 执行环境

沙箱会令pnpm切换本地存储并尝试重建依赖；已用正常权限按原锁文件/原存储恢复，最终UI构建验证依赖完整。后续此环境的pnpm安装/构建应维持原存储，或直接执行已安装的工具，不把包缓存问题误当产品错误。

最终0.4.164主宿主与隔离冒烟程序实际编译通过；最终原生自动回执同样通过并自动退出清理。机器可读回执：`2026-12-23-terminal-native-receipt.json`。标签显示稳定会话ID前缀，便于主对话明确指向目标；不以Tab数组下标作为执行身份。

## 顶部应用入口修正（0.4.164 → 0.4.165）

用户截图指出顶部“应用”菜单漏了终端；随后明确所有应用入口统一顶部图标平铺。已移除侧栏与查看菜单的终端重复入口，在原顶部下拉中提供浏览器/终端双列图标，沿用当前主题配色，保留失败反馈并增加打开中状态、方向键/Home/End切换和Esc回焦。

通过真实React组件本机Chrome预览，分别检查明暗两种主题；终端点击命中open_terminal_workspace、成功关闭菜单，方向键切换与Esc关闭通过，页面无异常。预览IPC为显式mock，因此本轮不声称在用户正在运行的主宿主中点击开窗已验证；独立窗口真实PTY证据仍见上一节。截图保存在output/playwright/apps-menu-{dark,light}.png（忽略的本地预览产物）。

验证：TypeScript与15项既有i18n回归通过，机械界面检查无命中；生产UI构建、cargo check和version:check通过。未新增功能状态或更改passes，未修改终端会话实现。
