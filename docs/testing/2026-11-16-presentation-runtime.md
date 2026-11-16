# 动态展示运行时首版实施与验证

日期：2026-11-16。版本：0.4.84 → 0.4.85（契约）→ 0.4.86（运行时与接入）。状态：**experimental**。计划见[phase2](../design/2026-11-16-presentation-runtime-phase2.md)，编写接口见[contract](../design/2026-11-16-presentation-authoring-contract.md)。

## 已实现

- 统一结果仍由`voice/results.sqlite3`管理ID、revision和对话关联。增量加入presentation/url，旧Markdown原文/ID保持，升级前备份旧表结构。生成包内容hash不可变，checkpoint单独保存；历史默认初始版本，用户显式恢复探索状态。
- 三种通用HTML模板、局部主题CSS和`Presentation` SDK；manifest/state/action有界校验。没有领域库名表、数学专用工具或产品内置适配器。Markdown保留现有轻量渲染；生成HTML可组合文字与交互模块。
- 独立回环资源服务仅提供当前包静态资源。可信外壳创建Blob文档，父CSP限制`frame-src blob:`，子页仅`sandbox=allow-scripts`，无同源、Tauri、麦克风、文件或通用Host代理；端口和lease在隐藏/切换/删除后撤销。退出sidecar取消准备任务、销毁实例和资源服务器。
- 公共npm精确版本、SHA512归档及文件SHA256校验、安全解压/缓存。static-assets只提取声明资源及许可；browser-bundle用独立固定hash的Node 22.20.0/npm/esbuild 0.28.0，不读取开发node_modules、用户npmrc或敏感环境，不执行第三方脚本/配置/插件。解析真实路径后再加载模块，进程输出/时间/磁盘有界，POSIX进程组/Windows Job保留取消边界。
- 持久草稿和异步准备/验证任务。真实Chromium校验ready、日志、实际SVG路径/输入/动作/数值、销毁重建状态往返，并记录宽/窄截图。仅验证通过的包可commit；保存、show、ready和音频播完不混用。
- 主Agent通过`presentation`工具包按需加载。语音常驻轻量`load_presentation`，仅当前请求加载领域工具；库文档不常驻，复用既有检索。支持inspect、带state_seq/幂等ID的act，用户变动使旧命令失败，未知执行回执不盲目重试。
- 固定版本导出为包含源码/资源/许可的ZIP，原生保存对话框选择目的地；ZIP仍需要Presentation宿主，不是独立网站。URL结果保存链接，复用现有应用浏览器并提供显式系统浏览器入口，不创建外站离线镜像。

## 验证证据

| 检查 | 结果与范围 |
|---|---|
| 语音/结果/工具包与新后端回归 | **421 passed, 1 skipped**；skip为需显式开启的真实浏览器测试；一项现有Starlette弃用警告 |
| 显式真实浏览器+契约测试 | **11 passed**，含曲线路径、交互、动作、状态往返、资源撤销和服务关闭 |
| 前端定向回归 | **39 passed**，含隐藏前刷新最后一个checkpoint；保留既有act环境warning |
| TypeScript/UI生产构建 | 0.4.86通过；保留已有chunk/Browserslist/动态import等提示 |
| Native Host | `cargo check --lib --offline`及结果单元测试1项通过；最终source Host release构建通过，13项已有Rust warning |
| macOS原生隔离探针 | 隔离Tauri/WebKit窗口：父页IPC正常，子页父DOM不可读、无Tauri internals、直接IPC不成功；包外自导航仍停留Blob，canary收到请求0。**不启动AppState、不加载凭据/真实会话** |
| JSXGraph 1.14.3 | 实际通用服务冷获取、校验归档；7项检查：真实曲线SVG路径、拖动a=-2后f(2)=-8、动作a=.5/h=-1/k=1后f(2)=5.5、状态往返；新service对象读取已归档结果通过 |
| 第二库gl-matrix 3.4.3 | 独立受管Node/npm/esbuild打包，真实浏览器长度平方14→17、3项检查、状态往返通过；未加入产品依赖 |
| 实际React组件浏览器QA | 浅/深/640px窄窗、用户参数checkpoint、显式恢复、失败重试通过；page_errors=[]，无页面水平溢出；**native IPC为mock，内容服务是真实实现** |
| 独立界面finish review | **ship，限提供的浏览器证据**；无material视觉修复。failure截图未完整呈现标题栏，标题栏在源码无条件渲染；不代表原生/真实语音验收 |

证据位于`output/playwright/presentation-runtime-implementation/`及`output/playwright/presentation-ui/`（本地生成，非产品资源）。最终复跑数学包hash为`90837df65df5c6d4ba7ce4aaa2bea7df3e22c3cf0fdaf8fe0c5de96d42009f10`；第二库包hash为`e0f81ac565e464fec74f72ef225b40f93d3df03331cfa916ba5ff196a6553989`。第三方库字节仅写隔离数据目录，未写产品源码/package/lock。

这些adapter由工程探针编写，**没有冒充真实Agent自主选库生成**。探针重建service对象也不是完整退出/重启应用。测试无真实麦克风或LLM调用；当前shell没有已配置的live LLM/Host桥，未提取其他进程或Keychain凭据补测。

## 复跑

从仓库根目录，使用已有sidecar环境及Playwright Chromium；首次依赖/Node获取需网络。以下数据目录必须是专用空目录，不能指向真实应用数据。相同目录复跑验证缓存/归档路径。

```sh
rtk proxy sidecar/.venv/bin/python -m pytest sidecar/tests/test_voice*.py sidecar/tests/test_presentations.py sidecar/tests/test_presentation_contract.py sidecar/tests/test_tool_packs.py -q
rtk proxy env TLB_PRESENTATION_BROWSER_TEST=1 sidecar/.venv/bin/python -m pytest sidecar/tests/test_presentations.py sidecar/tests/test_presentation_contract.py -q
rtk proxy sidecar/.venv/bin/python scripts/probe-presentation-libraries.py --mode math --data-root /tmp/tlb-presentation-math --output output/playwright/presentation-runtime-implementation
rtk proxy sidecar/.venv/bin/python scripts/probe-presentation-libraries.py --mode bundle --data-root /tmp/tlb-presentation-bundle --output output/playwright/presentation-runtime-implementation
rtk proxy sidecar/.venv/bin/python scripts/probe-presentation-native.py --output output/playwright/presentation-runtime-implementation/native-receipt.json
rtk proxy npm --prefix ui run build
rtk proxy node scripts/build-source-host.mjs --offline
rtk proxy node scripts/version.mjs check
```

原生探针会临时打开独立窗口并自动退出，需要macOS/Cargo/WebView。pnpm包装器在本机尝试自动安装时因registry/无TTY失败；实际构建改用已有npm及已安装依赖，未重装或升级依赖。

## 未完成的验收和限制

1. 加载新UI/Host/sidecar后，用真实主Agent和机器人从空扩展缓存完成选库、官方资料读取、生成/修正、提交与展示；验证短语音、播完、插话、迟到任务不抢占。
2. 完整应用退出/重启后从原历史卡片打开，阻断外网验证离线资源、固定初始版本与显式checkpoint恢复；实际原生保存ZIP和删除/共享包引用回收。
3. Windows WebView2/干净安装、工具链下载和Job取消；外站受管浏览器/CEF、站点拒绝嵌入和明确降级。当前复用browser workspace的原生fallback，不声称Windows/CEF已贯通。
4. 通用iframe并非CPU/内存硬沙箱；SDK协作释放资源不能保证恶意无限循环不阻塞。在线服务/SharedArrayBuffer不支持；WASM仅显式开启。化学、3D、CAD大型库需要逐任务兼容和科学正确性验证。
5. 验证失败当前返回有界错误；尚无通用的失败截图浏览/修复编辑器。语义interaction不会自动产生新Agent任务；目前工具通过inspect/act读取和操作状态。
6. Excalidraw渐进绘制和精细讲解时间线仍是第三阶段。旧Markdown实机验收和其他既有false项保持。

P01具备契约/本地生命周期证据；其余P02–P07保持experimental且passes=false，直到各自完整验收满足。
