# 网络情境观察

- **状态**：experimental
- **日期**：2026-09-08

## 用户怎么用

勾选领域（AI、科技、金融……），不要填 URL。系统观察该领域的预置知名源，并用搜索补漏。

## 抓取复用

复用 `tools/crawler.py` 的 `fetch_page_excerpt`（底层仍是文章采集用的 Scrapling/trafilatura），以及 `tools/search.py` 的 `_do_web_search`。

**不复用** `ingest_agent.run_ingest`：那条链路会 LLM 摘要并产出 `NoteDraft`。网络观察只写 `PerceptEvent`（标题 + URL），不落笔记。

## 节奏

- 站点 / RSS：约 15 分钟，ETag + 条目 guid 去重
- 搜索：每领域约 6 小时 1 次，最多 5 条新标题
- 由现有 15 秒 `AutonomyScheduler` 触发，传感器内部看 `next_at`，不把 HTTP 打进每个 tick

## 边界

- 目录外的域名不会自动变成长期订阅
- 默认只记录，不进议程
- 失败冷却，不让调度器崩溃
