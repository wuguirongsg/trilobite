# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

用户在本地及远程 SSH 终端中完成操作，也可通过 Trilobite 主智能体委托同一会话的工作。

## Product Purpose

独立开窗的人机协作终端。支持本地 shell、多个持续运行的 Tab 和随后接入的保存 SSH 连接；SFTP 目录树后排。

## Stack

用户已确认 Tauri/React、Rust 会话内核、xterm.js WebGL 的设计和实施计划。

## Capabilities and Constraints

终端内不放 Agent 对话。主智能体通过工具桥操作明确绑定的 session_id，用户随时接管。主界面隐藏不影响终端；退出整个宿主统一清理。planned、experimental 与已验收能力明确区分。

## Operating Context

用户认可连接列表、多 Tab、终端主区域、紧凑状态/接管控件的结构。已有浏览器是同仓的独立协作应用，现有界面身份作为设计参照，不重做主智能体界面。

## Evidence on Hand

需求及用户确认见 `docs/design/2026-12-23-collaborative-terminal.md`；任务顺序见同日实施计划。功能状态以features.json为准。无终端性能或跨平台验收结论可提前展示。
