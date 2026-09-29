# 伙伴智能体旧方案归档（2026-09-23）

## 状态

本目录中的材料已经归档，只用于追溯历史讨论、理解曾经尝试过的方向和复盘取舍。

它们**不是当前产品定义、架构约束、实施计划或待办来源**。后续伙伴智能体重新定位时，不默认继承其中的 `OrganismCore`、SNN、Concern、Direction、Workstream、Manager/Research 双角色、Research 委派、DelegationTrace、Orb 或 Quick Panel 等概念；任何概念若再次采用，必须在新设计中从问题和证据重新论证。

当前代码基线为 `f670af78d58f30ffa708d565fa65ed884a3e1bea`：伙伴智能体仅保留独立窗口、独立 `companion` 会话空间和共享 ReAct 对话能力。

## 归档范围

- `requirements/`：旧的内生能动性需求假设。
- `design/`：OrganismCore V1、伙伴统一设计、UI、路线图、普通对话 MVP 计划及验收稿。
- `decisions/`：旧方案形成过程中的 ADR 与边界裁决。
- `assets/`：旧伙伴 UI 概念图及生成提示。

## 使用规则

1. 新伙伴设计不得把本目录文件列为“上位设计”“当前规格”或直接实施依据。
2. 可以在竞品/历史方案比较、失败复盘或概念来源说明中引用，但必须明确标注“历史参考”。
3. 当前事实以代码、`.harness/state/current-sprint.md`、`.harness/state/features.json` 和后续新建的设计文档为准。
4. 不在归档文件内继续迭代；需要复用的思想应重新写入新的设计文档并附新的论证与验收标准。
