# ADR：以 ~/.trilobite 为唯一数据根，工作区不再写入 .inknote

- 日期：2026-09-07
- 状态：Implemented

## 决策

1. 全局状态根为 `~/.trilobite`，不使用 Tauri `Application Support` 作为长期根（源码安装无安装包身份）。
2. 首次启动吸收已有 `app_data_dir`（含 `trilobite.db`）。
3. 按 `projects/{project_id}/` 存放原 vault `.inknote` 下的索引、历史、库、资源、scratch。
4. 用户工作区零 Trilobite 私有目录。
5. 知识图谱存储与工具包退役。
