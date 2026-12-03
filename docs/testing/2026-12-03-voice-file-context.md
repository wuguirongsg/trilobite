# 语音讲 PPT 重复读取讲稿排查

状态：FIX implemented，0.4.140 → 0.4.141。真实模型、麦克风、原生文档窗口与扬声器组合验收仍待完成，features.json 不变。

## 现场证据

只读检查开发数据根 `~/.trilobite-dev/memory/events-v1/voice-turns.jsonl` 与 `logs/sidecar/trilobite.jsonl`。截图对应请求 `fc8cd11a-d9d9-40d7-80a3-9f869de724e6`：2026-12-03 11:58:59 用户要求直接打开讲解，12:00:55 因 no_progress 停止，时间均为 Asia/Shanghai。

- 实际运行 30 个模型轮次（0–29）、31 次工具调用。
- 打开 `output/trilobite-launch-deck.pptx`、read_pptx、搜索、列目录均返回结果；PPT 解析结果非空。
- 随后 25 次 read_file 都在读取 `output/trilobite-launch-deck.script.md`。调用改变 offset/limit，反复从第一页讲稿开始读；原始工具回执中有非空正文，最后一次触发重复检测。
- 本请求没有调用 document_control 或 speak_text，尚未进入翻页与实际播报。后续助手所称“成功但内容为空”与原始回执不符，不能以模型自述代替文件证据。
- 现场讲稿为 234 行、3462 字符、9188 字节，PPT 共 11 页。日志显示工具上下文约 4k–11k 字符，未用满 18000 字符预算。

## 已复现的缺陷

`VoiceToolContext` 原来只保留最近三批原始工具结果，即使还有字符预算也折叠正文。文件查询快速等待 0.4 秒后先返回 running，自动取得终态又追加一批 query_status，进一步挤掉原始读取批次。折叠索引丢失 offset/limit/char_offset，也不保留嵌套文件正文的字符数、内容哈希和 EOF 游标。模型既难区分已读片段，又容易将“正文已折叠”理解成“工具没有返回正文”。

用现场真实讲稿、真实 file_query 分三段读取（offset 1/81/161、limit 80），模拟异步终态及四个后续规划调用，对比修复前 HEAD 模块与本次实现：

| 实现 | 后续模型可见讲稿片段 | 上下文字符 | 保存记录数 |
| --- | ---: | ---: | ---: |
| 修复前 | 0/3 | 1922 | 10 |
| 修复后 | 3/3 | 6539 | 7 |

这证明结果保留机制确实会丢掉刚读到的讲稿，且与截图中的反复读取相符；不将离线复现等同于真实模型修复后的整场演讲验收。

## 修复内容

- 异步终态原位更新对应任务记录，保留原工具调用及分页参数，避免自动回执重复占批次。
- 成功的文件正文可在原有 18000 字符预算内跨规划批次保留；超预算仍折叠，不扩大上下文上限。索引保存正文字符数、分页参数、哈希及明确的 EOF，并指引优先 query_status 取回既有任务结果。
- 每轮装配按当前 scope revision 清除已失效的项目结果；切项目及缓存回读仍核对当前范围，不绕过作用域。
- 未调整重复检测阈值，也未添加读取或项目切换授权门槛。

另外核对 12 月 2 日 22:18 请求 `e029af3b-e37a-46f0-8c59-d1309fea8f25`：连续 next 复用了已完成任务 `bdb67…`，回执一直停在第 2 页，模型通过 show_page 绕过。相对导航曾只按 action 参数去重，无法区分“同一个请求重放”与“上一页完成后的下一次翻页”。本次为 next/prev 纳入模型调用 ID：相同调用仍幂等，已确认后的新调用才是新步；上一步仍在执行或外部结果未知时阻止新步并返回待确认任务编号。修复文档重挂载重试后 query_status 仍查询第一次失败 action ID 的问题，改查最终实际提交的 action ID。

## 验证

新增回归覆盖三段异步文件正文保留、原调用参数、预算与折叠索引 EOF、作用域变化清理、连续相对翻页与同调用重放、未知结果不重复提交、重挂载后的回执查询。

```sh
rtk proxy sidecar/.venv/bin/python -m pytest sidecar/tests/test_voice*.py -q
rtk proxy pnpm version:check
rtk proxy pnpm --dir ui build
rtk proxy git diff --check
```

完整语音回归 **598 passed**（125.07 秒），定向上下文/应用工具/长循环/ReAct 回归 **64 passed**（18.08 秒）；版本、差异检查及前端生产构建通过。Cargo.lock 由 `cargo update --offline -p tlb-tauri` 同步，仅更新本地包版本。有既有 Starlette 弃用与构建资源体积提示。

后续原生验收须完整重启应用及 Python sidecar，再用同一 PPT 与讲稿验证：只按游标读取缺少部分，进入逐页导航和 speak_text，逐段等待 playback_completed，连续 next 的页码真实递增。仅重开 PPT 不会加载新的 Python 逻辑；自动测试不代表该组合已经通过。
