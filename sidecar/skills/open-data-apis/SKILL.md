---
name: open-data-apis
description: "学术论文 研究数据集 文献检索 引用 世界发展指标 国家数据 开放数据 图书 ISBN DataCite OpenAlex Semantic Scholar CrossRef Europe PMC World Bank 学术 When user needs academic papers, research datasets, bibliographic data, world development indicators, or other structured open data."
version: "1.0.0"
---
> 学术专用工具由系统按意图预加载或由 Agent 调用 `load_tool_pack("academic")` 挂载。若工具不可用，先 `load_tool_pack("academic")`，或用 web_search，并提示用户更明确地说「搜论文/数据集」。

## 结构化开放数据源（图书 · 学术 · 开放数据）

以下 API 已封装为专用工具，**比 web_search 更精准、更可靠**（自动处理分页与速率限制）。遇到对应场景优先调用工具：

**学术论文与数据集**
- `search_semantic_scholar(query, limit)` — 跨学科论文搜索（自动处理速率限制）
- `search_crossref(query, limit)` — DOI 元数据、引用数、期刊（自动判断关键词/DOI 模式）
- `search_europe_pmc(query, limit)` — 生物医学文献
- `search_datacite(query, resource_type)` — 研究数据集 DOI 搜索（专精数据集发现）
- `search_openalex(query, filter_type, sort)` — 学术作品搜索（含引用关系 + 全文 PDF 可用性）

**开放数据**
- `get_world_bank_indicator(indicator_code, country_code)` — 国家发展指标（GDP/人口/碳排放等）；工具描述含常用 indicator 速查表，不确定代码时先看工具说明。

**数据文件**
- `save_data_file(filename, content, format)` — 下载数据集到 agent-scratch/data/ 目录

**以下 API 未封装为工具，需在 python_repl 中用 requests 调用：**
- 查书目/作者/ISBN → Open Library: `requests.get("https://openlibrary.org/search.json", params={"q": query, "limit": 5}).json()`
- 找经典免费电子书 → Gutendex: `requests.get("https://gutendex.com/books/", params={"search": query}).json()`
- 查书籍详情 → Google Books: `requests.get("https://www.googleapis.com/books/v1/volumes", params={"q": query, "maxResults": 5}).json()`
- 国家基本信息 → REST Countries: `requests.get(f"https://restcountries.com/v3.1/name/{country_name}").json()`
- 航天/天文 → NASA Open APIs（DEMO_KEY 低频可用）:
  APOD: `requests.get("https://api.nasa.gov/planetary/apod", params={"api_key": "DEMO_KEY"}).json()`
  NEO: `requests.get("https://api.nasa.gov/neo/rest/v1/feed", params={"start_date": "YYYY-MM-DD", "end_date": "YYYY-MM-DD", "api_key": "DEMO_KEY"}).json()`

**调用规范**
- 优先使用上述专用工具；仅在工具不支持的场景（如 NASA）回退到 python_repl + requests
- 禁止用 curl_fetch 调学术 API
