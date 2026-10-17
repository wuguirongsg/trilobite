# 启动早期 hover 失效排查（2026-10-17）

状态：VERIFY / 部分定位；未改产品实现，未重启用户应用，未修改 features。

## 用户反馈

启动后约一分钟，点击有效但 hover 无反馈，历史对话行的重命名/归档/删除按钮不出现，随后自行恢复。

## 已确认

- 当前进程为 `target/debug/tlb-tauri`，开发模式。
- `HistoryPanel.tsx:458` 的操作按钮由 `group-hover/conv` CSS 控制 opacity 与 pointer-events；不依赖模型或 sidecar 就绪，没有一分钟等待逻辑。
- `lib.rs` 的 setup 同步调用 `AppState::init`，其 `state.rs:141` 无条件调用 `SearchIndex::rebuild_workspace`。实现位于 `crates/trilobite-capability/src/search.rs:224`，清空已有文档/指纹，遍历工作区、逐文件添加、commit。此调用在主窗口创建前，阻塞启动主线程。
- 本机 `.trilobite-dev/logs/host/trilobite.jsonl`：20:04:17.334 开始出现本次启动日志；20:04:17.851–20:04:44.056 持续 Tantivy commit/flush/merge；20:04:44.268 sidecar spawn，20:04:44.271 Host API ready，20:04:46.650 sidecar ready。启动中确实存在约 27 秒索引工作，Python 启动约 2.4 秒。没有精细 span，27 秒是日志区间，非函数独立计时。
- 窗口创建后、setup 返回前仍同步调用 `keychain::load_all_keys`（`lib.rs:644`）；首次缓存缺失会执行旧凭据迁移及多次系统读取。它是另一个主线程风险，不能由本轮日志证明耗时一分钟。未直接读取系统凭据。

## 未确认

- 未在用户所述故障窗口内采样 Rust 主线程、WebContent 或真实鼠标事件，不能确认 hover 失效的唯一根因。
- 索引工作在主窗口创建前；不能用它直接解释主窗口已经可点击后的全部 hover 失效时间。
- 点击有效且纯 CSS hover 无效提示应检查原生 mouse-move/窗口激活/跟踪区域，以及主线程阻塞；不能据此直接断言 WebKit 缺陷。

## 建议后续

1. 复现启动最初一分钟，记录窗口显示时间、hover 恢复时间；采样宿主主线程和 WebContent，并记录 mousemove/pointermove、:hover 命中与 JS 心跳。
2. 把启动全文索引扫描移出 UI 主线程，优先复用持久索引，后台更新；设计好索引未就绪期间查询及工作区切换的互斥/版本语义。
3. 钥匙串读取继续使用现有唯一边界，若计时确认慢，仅调整调度，不绕过授权/修改凭据监督边界。
4. 在真实 Tauri 窗口验证 hover、点击、历史按钮及搜索行为。浏览器模拟或构建通过不能替代此验收。
