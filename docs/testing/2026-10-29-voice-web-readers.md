# 语音联网正文、浏览器与 JSON 读取

日期：2026-10-29。状态：implemented / experimental；原生语音和真实配置模型组合待验，features 原值保留。

## 范围

按用户选择只新增 fetch_webpage、playwright_browse、fetch_json 到语音只读白名单，不接 fetch_article_previews（新闻/A2UI 预览本轮不需要）。复用既有工具 .func 实现，不复制抓取引擎、不更换搜索供应商、不新增新闻/天气业务 API。

- voice/read_tools.py：严格参数 schema；浏览器发现/网络代理与证书环境白名单；不传 Host/模型/搜索密钥给网页读取 worker。JSON 缓存使用当前应用实际数据根（TRILOBITE_DATA_DIR 优先），不落回另一个生产/开发目录，不依赖 cwd。
- voice/query_worker.py、web_queries.py：项目无关的受管 worker 分发；只接受无内嵌用户名密码的公开 HTTP(S) 目标，并复用 datasource 的 URL/DNS 预检。现有读器重定向/浏览器子资源/DNS rebinding 行为未重写，不宣称完整网络沙箱。
- 页面结果保留来源 URL/host、读取时刻与截断标记；JSON 保留原始 fetched_at/cached/age_seconds/ttl_seconds，超大 JSON 回 data=null + 标记为截断的 data_excerpt，避免把半截 JSON 当完整对象。转义后仍有界，避免 worker 二次截断丢来源。
- 既有工具的 ERROR/失败字符串转换成安全失败码；新工具失败/进程异常记 failed，不将读取失败当有效证据。库 stdout 诊断转 stderr，不污染单条 JSON 回执；正文/参数/异常详情不记日志。
- 独立浏览器只执行已有固定 get_content，不引入交互工具或任意脚本；沿用 worker 25秒等待和任务30秒总期限/进程组回收，因此不会无界等待现有浏览器内部30秒导航。
- react.py：优先搜索后正文读取，动态/失败再浏览器渲染；公开 JSON 地址要有依据；核对新闻日期、天气城市/预报日期和缓存，抓取时间不等于事实发生时间。

插话取消当前生成/播报但保留查询；明确取消会回收任务自有进程树。不会因此向 B 派单或写入 B 目标对话。

## 自动验证

相关后端组合：150 passed，已有 Starlette/httpx 弃用警告1条；最后补新工具非零退出失败分支后，四组定向回归66 passed。命令（sidecar/）：

```sh
rtk proxy .venv/bin/python -m pytest tests/test_voice_web_queries.py tests/test_voice_read_tools.py tests/test_voice_react.py tests/test_voice_tool_tasks.py tests/test_voice_dialogue.py tests/test_voice_service.py tests/test_voice_duplex.py tests/test_voice_providers.py -q
```

覆盖白名单仅三项、严格参数拒绝交互/脚本、危险 URL、真实 worker 失败脱敏、既有读器复用、JSON 实际缓存命中/原始时间、超大中文与转义结果、Host不可用时联网查询、多步搜索→正文失败→渲染→JSON→最终回答、三个新增工具被插话后继续且新时间问句不等待、明确取消回收实际 worker/子进程。模型链路使用确定性替身，不冒充真实模型决策验证。

## 真实联网冒烟

首先在当前执行沙箱内，三个读器均返回失败；随后经自动批准在沙箱外运行同一 run_worker 链路，三项全部成功：

| 工具 | 目标 | 结果 |
|---|---|---|
| fetch_webpage | https://www.example.com | ok=true，有正文、来源，无截断 |
| playwright_browse | https://www.example.com | ok=true，实际已安装 Chromium 独立无头读取成功 |
| fetch_json | https://httpbin.org/json | ok=true，有结构化内容与来源，无截断 |

使用临时应用数据根，自动清理测试 JSON 缓存，不操作用户现有浏览器。此证据仅证明真实 transport/工具链可用，不证明任意新闻或天气站点可读，也不证明实际语音模型已经正确选取城市、日期和来源。未更改 UI，未运行不相关前端构建。

## 原生短测

完整重启 sidecar 后重新开始语音：

1. 问今天具体主题的新闻，要求读取一条原文并说明来源/日期；不能只报首页或搜索摘要。
2. 插话改问“上海今天和明天的天气”，确认识别新问题、查询继续、城市日期明确且不串新闻结果。
3. 查询未完成时问“现在几点”；应不等待旧网页。
4. 说“刚才的天气不用查了”；应明确取消对应查询，不恢复旧回答。
5. 遇到登录墙/抓取失败/超时时，应如实说明，不能编造天气数字或声称空结果就是没有新闻。

首PCM、插话延迟及实际配置模型的工具选择仍需此次原生验证；V03/V04及整体功能 passes 不变。
