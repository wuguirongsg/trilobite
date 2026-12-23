# ADR：第二个协作应用——终端

日期：2026-12-23

状态：**proposed**，待用户评审；仅设计，未实施或排入 Sprint。

## 背景

用户希望在协作浏览器后建设人机共用的图形终端，支持本地操作、SSH 保存连接、多 Tab，追求 GPU 加速和接近 Termius / 所提「kalu」的体验。SFTP 目录树及上传下载优先级较低。

## 建议决策

1. 产品采用独立终端窗口，同仓共享现有宿主与 Agent；独立安装包后排。
2. 首选 Tauri / React + xterm.js WebGL；Rust/Tokio 管理会话，portable-pty 承载本地 PTY，russh 承载远程交互 channel，后续 russh-sftp。
3. 用户与 Agent 操作同一 session，宿主执行输入租约与接管版本屏障。人工接管不被描述为撤销已经执行的命令。
4. 原型阶段同时验证 GPU/多会话性能与最小人机接管；若 WebView 路径未达目标，在扩展产品前对照原生 GPUI + VT 内核或完整终端下游路线。
5. 正式建设之前先冻结平台、认证支持范围及可重复负载，不以“WebGL 已开启”代替性能证据。

## 理由与代价

复用现有 Tauri、React、Rust 和 Python Agent 可降低第一版交付成本。代价是 WebView、IPC 和 JS 解析仍可能形成吞吐瓶颈，需要流控、终端实例独立于 React 生命周期以及 GPU 降级验证。

libghostty-vt 是值得后续评估的终端状态内核，不等于可直接嵌入的完整跨平台 GPU 控件。WezTerm / Kaku 下游可利用成熟终端，但增加整套应用维护与产品整合成本。详细资料及引用见设计文档。

## 验证与状态

已核对当前代码图、浏览器宿主与工具桥、现有 TUI 设计，以及上游官方技术资料。未进行终端实现、性能实测或真实 SSH 连接。features.json、Sprint、版本号保持原状态。

完整设计：[人机协作终端](../../../docs/design/2026-12-23-collaborative-terminal.md)。
