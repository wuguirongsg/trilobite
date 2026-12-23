# 协作应用目录与终端验证

状态：experimental。用户已授权按任务计划开始实现；功能状态以features.json为准。

## T00 目录迁移

- 0.4.161 → 0.4.162。`experiments/cef-browser` → `apps/browser`；源码、资源、锁文件及已有忽略构建产物一起迁移。宿主优先新目录，同时识别旧目录产物；用户数据/profile/二进制名保持原样。
- `cargo test --manifest-path apps/browser/Cargo.toml --locked --offline --no-default-features`：75+2通过。
- `cargo test -p tlb-tauri cef_helper::tests --lib --offline`：7通过；沙箱随机端口绑定不可用，正常本地权限重跑通过。
- `node --test apps/browser/tests/*.test.mjs`：15通过/2失败；从迁移前HEAD提取原始assets/tests到独立临时目录复验，同样两个失败（旧inventory断言缺rect、toolbar state mock缺本地化字典）。本次不修无关基线问题。
- shell构建脚本语法通过；PowerShell未在Windows运行。原生构建因CEF依赖未缓存触发下载，待回收结果；既有移动过来的.app不当作新源码构建证据。
- 迁移本身不代表浏览器原有实机功能通过，feat-apps-layout暂保持false。

## T01 本地会话内核

0.4.162 → 0.4.163。`apps/terminal`进入根Rust workspace。真实PTY、固定会话ID、输入控制版本、稳定action_id回执、屏幕序号、128KiB输出窗口及关闭清理已接入。

实际macOS测试覆盖读写、resize/退出码、会话隔离、旧Agent输入拒绝/动作重放与不同载荷拒绝、输出背压关闭。发现并修复：macOS中生产者可能卡在满PTY写入，即使发出终止信号也需继续排空输出到EOF才会真正退出。回归保留此场景。

这只验证独立会话内核，不等于可见窗口、SSH、主模型或Windows已验收。
