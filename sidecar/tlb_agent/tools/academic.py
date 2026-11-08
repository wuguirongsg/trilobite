"""学术 API 工具集合。

研究数据集搜索：
  search_datacite     — DataCite DOI 元数据搜索（专精数据集发现）
  search_openalex     — OpenAlex 学术作品搜索（含引用关系 + 全文可用性）

学术论文搜索（从 system prompt 迁移为专用工具）：
  search_semantic_scholar — Semantic Scholar 跨学科论文（自动处理速率限制）
  search_crossref         — CrossRef DOI 元数据/引用（自动判断关键词/DOI 模式）
  search_europe_pmc       — Europe PMC 生物医学文献

开放数据：
  get_world_bank_indicator — 世界银行发展指标（内置常用 indicator 速查表）

数据落盘：
  save_data_file           — 下载数据集到 agent-scratch/data/ 目录
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any

import requests
from langchain_core.tools import tool

_UA = "Trilobite/0.1 (research assistant; https://github.com/inknode)"


def _settings():
    from tlb_agent.core.settings import AgentSettings
    return AgentSettings()


def _vault_path() -> Path:
    s = _settings()
    if not s.tlb_vault_path:
        raise ValueError("vault path 未配置（TLB_VAULT_PATH 未设置）")
    return Path(s.tlb_vault_path).resolve()


# ── 通用结果格式 ──────────────────────────────────────────────────────────────

def _fmt_items(items: list[dict], fields: list[tuple[str, str]]) -> str:
    """将结构化结果列表格式化为可读文本。
    fields: [(显示名, dict-key), ...]
    """
    if not items:
        return "没有找到结果。"
    lines = []
    for i, item in enumerate(items, 1):
        lines.append(f"{i}. **{item.get('title', '(无标题)')}**")
        for label, key in fields:
            val = item.get(key, "")
            if val:
                if isinstance(val, list):
                    val = ", ".join(str(v) for v in val[:5])
                lines.append(f"   {label}: {val}")
        if item.get("url"):
            lines.append(f"   {item['url']}")
    return "\n".join(lines)


# ── search_datacite ───────────────────────────────────────────────────────────

_DATACITE_RESOURCE_TYPES: dict[str, str] = {
    "Dataset": "dataset",
    "Text": "text",
    "Software": "software",
    "Image": "image",
    "Collection": "collection",
    "InteractiveResource": "interactive-resource",
    "Sound": "sound",
}


@tool
def search_datacite(
    query: str,
    resource_type: str = "Dataset",
    page_size: int = 10,
    page: int = 1,
) -> str:
    """搜索 DataCite DOI 元数据，专精研究数据集发现。

    query:         搜索关键词，支持 OpenSearch 语法（如 'titles.title:climate'）
    resource_type: 资源类型过滤 — Dataset / Text / Software / Image / Collection / Sound（默认 Dataset）
    page_size:     每页结果数（默认 10，最大 100）
    page:          页码（1-based）

    返回数据集标题、DOI、作者、发布者、发布年份、描述和访问链接。
    获得 DOI 后可用 search_crossref 查询更详细的引用和期刊信息。
    """
    rt = _DATACITE_RESOURCE_TYPES.get(resource_type, "dataset")
    try:
        resp = requests.get(
            "https://api.datacite.org/dois",
            params={
                "query": query,
                "resource-type-id": rt,
                "page[size]": min(page_size, 100),
                "page[number]": page,
                "affiliation": "true",
            },
            headers={"User-Agent": _UA},
            timeout=20,
        )
        resp.raise_for_status()
        data = resp.json()
        raw_items: list[dict] = data.get("data", [])
        items: list[dict] = []
        for d in raw_items:
            attrs: dict = d.get("attributes", {})
            titles = attrs.get("titles", [{}])
            title = titles[0].get("title", "") if titles else ""
            creators = attrs.get("creators", [])
            author_names = [c.get("name", "") for c in creators if c.get("name")]
            publisher = attrs.get("publisher", "")
            year = attrs.get("publicationYear", "")
            descriptions = attrs.get("descriptions", [{}])
            desc = descriptions[0].get("description", "")[:300] if descriptions else ""
            doi = attrs.get("doi", "")
            url = attrs.get("url", "") or (f"https://doi.org/{doi}" if doi else "")
            rt_label = attrs.get("types", {}).get("resourceTypeGeneral", "")
            items.append({
                "title": title,
                "doi": doi,
                "author": ", ".join(author_names[:5]),
                "publisher": publisher,
                "year": str(year),
                "description": desc,
                "type": rt_label,
            })
        return _fmt_items(items, [
            ("DOI", "doi"),
            ("类型", "type"),
            ("作者", "author"),
            ("发布者", "publisher"),
            ("年份", "year"),
            ("描述", "description"),
        ])
    except Exception as e:
        return f"DataCite 搜索失败: {e}"


# ── search_openalex ───────────────────────────────────────────────────────────

_OPENALEX_TYPES = ["article", "book", "dataset", "preprint", "dissertation", "book-chapter"]


def _normalize_openalex_sort(sort: str) -> str:
    """Normalize sort parameter to OpenAlex API format (field:asc|desc)."""
    s = (sort or "").strip()
    if not s:
        return "cited_by_count:desc"
    if ":" in s:
        return s
    direction = "desc" if s.startswith("-") else "asc"
    field = s.lstrip("-+").strip()
    if not s.startswith("-") and not s.startswith("+"):
        direction = "desc"
    return f"{field}:{direction}"


@tool
def search_openalex(
    query: str,
    filter_type: str = "",
    sort: str = "cited_by_count:desc",
    per_page: int = 25,
) -> str:
    """搜索 OpenAlex 学术作品库（含论文、预印本、图书、数据集等）。

    query:       全文搜索关键词，支持短语/组合（如 'tool call agent benchmark'）
    filter_type: 可选作品类型过滤 — article / book / dataset / preprint / dissertation（默认空，不限制类型，搜索全部作品）
    sort:        排序字段 — cited_by_count:desc / publication_date:desc / relevance_score:desc（默认 cited_by_count:desc）
    per_page:    返回结果数（默认 25，最大 200）

    返回标题、DOI、发布日期、被引次数、开放获取状态（含 PDF 链接）、作者（前 5 位）、主题标签。
    """
    try:
        api_key = _settings().tlb_openalex_api_key or ""
        per_page = min(per_page, 200)
        norm_sort = _normalize_openalex_sort(sort)
        all_results: list[dict] = []
        cursor = "*"
        while len(all_results) < per_page:
            params: dict[str, Any] = {
                "search": query,
                "sort": norm_sort,
                "per_page": min(per_page - len(all_results), 200),
                "cursor": cursor,
            }
            if filter_type and filter_type.strip() in _OPENALEX_TYPES:
                params["filter"] = f"type:{filter_type.strip()}"
            if api_key:
                params["api_key"] = api_key
            resp = requests.get(
                "https://api.openalex.org/works",
                params=params,
                headers={"User-Agent": _UA},
                timeout=20,
            )
            resp.raise_for_status()
            data = resp.json()
            for w in data.get("results", []):
                title = w.get("title", w.get("display_name", ""))
                doi = w.get("doi", "").lstrip("https://doi.org/") if w.get("doi") else ""
                pub_date = w.get("publication_date", "")
                cited = w.get("cited_by_count", 0)
                oa = w.get("open_access", {})
                is_oa = oa.get("is_oa", False)
                oa_url = oa.get("oa_url", "") or ""
                pdf_url = ""
                if oa.get("oa_url"):
                    pdf_url = oa["oa_url"]
                elif w.get("primary_location", {}).get("pdf_url"):
                    pdf_url = w["primary_location"]["pdf_url"]
                authorships = w.get("authorships", [])
                author_names = [
                    a.get("author", {}).get("display_name", "")
                    for a in authorships[:5]
                ]
                topics = [
                    t.get("display_name", "")
                    for t in w.get("topics", [])[:3]
                ]
                all_results.append({
                    "title": title,
                    "doi": doi,
                    "date": pub_date,
                    "cited": str(cited),
                    "is_oa": str(is_oa),
                    "authors": ", ".join(author_names),
                    "topics": ", ".join(topics),
                    "oa_url": pdf_url,
                })
            cursor = data.get("meta", {}).get("next_cursor")
            if not cursor or len(data.get("results", [])) == 0:
                break
        return _fmt_items(all_results[:per_page], [
            ("DOI", "doi"),
            ("日期", "date"),
            ("被引", "cited"),
            ("作者", "authors"),
            ("开放获取PDF" if any(r.get("oa_url") for r in all_results[:per_page]) else "开放获取链接", "oa_url"),
            ("主题", "topics"),
        ])
    except Exception as e:
        return f"OpenAlex 搜索失败: {e}"


# ── save_data_file ────────────────────────────────────────────────────────────

_SAFE_FORMATS = {"csv", "json", "txt"}


@tool
def save_data_file(
    filename: str,
    content: str,
    format: str = "csv",
) -> str:
    """将数据写入 agent-scratch/data/ 沙箱目录，供后续分析或查阅。

    filename: 文件名（不含路径和扩展名，如 'climate_data'）
    content:  文件内容
    format:   文件格式 — csv / json / txt（默认 csv）

    文件落盘到 {vault}/.inknote/agent-scratch/data/ 目录。
    后续可用 python_repl 读取该文件进行分析，或用 read_text 查看内容。
    """
    if format not in _SAFE_FORMATS:
        return f"不支持的格式 '{format}'，仅支持: {', '.join(sorted(_SAFE_FORMATS))}"
    safe_name = re.sub(r"[^\w\u4e00-\u9fff\-.]", "_", filename).strip("_")
    if not safe_name:
        return "文件名无效"
    try:
        from tlb_agent.core.paths import scratch_dir

        data_dir = scratch_dir() / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        filepath = data_dir / f"{safe_name}.{format}"
        filepath.write_text(content, encoding="utf-8")
        size_kb = len(content.encode("utf-8")) / 1024
        return f"已保存: {filepath}（{size_kb:.1f} KB）"
    except ValueError as e:
        return str(e)
    except OSError as e:
        return f"写入失败: {e}"


# ── search_semantic_scholar ───────────────────────────────────────────────────

@tool
def search_semantic_scholar(
    query: str,
    limit: int = 10,
    fields: str = "title,authors,year,abstract,openAccessPdf,citationCount",
) -> str:
    """搜索 Semantic Scholar 跨学科论文库（覆盖比 arXiv 更广）。

    query:  搜索关键词
    limit:  返回结果数（默认 10，最大 100）
    fields: 返回字段，逗号分隔（默认: title,authors,year,abstract,openAccessPdf,citationCount）

    如遇限流 (429)，自动提示 Agent 改用 search_openalex / search_arxiv / search_crossref。
    """
    limit = min(limit, 100)
    try:
        params = {
            "query": query,
            "limit": limit,
            "fields": fields,
        }
        headers = {"User-Agent": _UA}
        s2_key = (
            _settings().tlb_semantic_scholar_api_key
            or os.environ.get("S2_API_KEY", "")
            or os.environ.get("SEMANTIC_SCHOLAR_API_KEY", "")
        )
        if s2_key:
            headers["x-api-key"] = s2_key

        resp = None
        for wait in [0, 2, 5]:
            if wait:
                time.sleep(wait)
            resp = requests.get(
                "https://api.semanticscholar.org/graph/v1/paper/search",
                params=params,
                headers=headers,
                timeout=20,
            )
            if resp.status_code != 429:
                break
        if resp is not None and resp.status_code == 429:
            return (
                "【Semantic Scholar 触发 API 速率限制 (HTTP 429)】\n"
                "当前匿名 API 请求受到 Semantic Scholar 限制。\n"
                "请立即改用以下替代学术搜索工具（不要重复重试 search_semantic_scholar）：\n"
                "1. search_openalex(query) — 推荐，覆盖最全的学术文献与引用关系\n"
                "2. search_arxiv(query) — 计算机/物理/数学 preprint 检索\n"
                "3. search_crossref(query) — 全网期刊/会议 DOI 与元数据检索"
            )
        resp.raise_for_status()
        data = resp.json()
        papers = data.get("data", [])
        if not papers:
            return "没有找到相关论文。"
        items: list[dict] = []
        for p in papers:
            title = p.get("title", "")
            authors = [a.get("name", "") for a in p.get("authors", [])]
            year = str(p.get("year", ""))
            abstract = (p.get("abstract") or "")[:300]
            cited = p.get("citationCount", 0)
            pdf = p.get("openAccessPdf", {})
            pdf_url = pdf.get("url", "") if pdf else ""
            paper_id = p.get("paperId", "")
            url = f"https://www.semanticscholar.org/paper/{paper_id}" if paper_id else ""
            items.append({
                "title": title,
                "authors": ", ".join(authors[:5]),
                "year": year,
                "cited": str(cited),
                "abstract": abstract,
                "pdf": pdf_url or url,
            })
        return _fmt_items(items, [
            ("年份", "year"),
            ("被引", "cited"),
            ("作者", "authors"),
            ("摘要", "abstract"),
            ("链接", "pdf"),
        ])
    except Exception as e:
        return f"Semantic Scholar 搜索失败: {e}"


# ── search_crossref ───────────────────────────────────────────────────────────

_DOI_PATTERN = re.compile(r"^10\.\d{4,}/")


@tool
def search_crossref(query: str, limit: int = 10) -> str:
    """搜索 CrossRef 学术元数据库（DOI、引用数、期刊信息）。

    query: 搜索关键词 或 完整 DOI（如 '10.1038/nature12373'）。
           工具自动判断：匹配 DOI 格式走精确查询，否则走关键词搜索。
    limit: 返回结果数（默认 10）

    适用场景：通过标题/关键词查论文元数据；通过 DOI 查精确引用信息和期刊。
    """
    try:
        headers = {"User-Agent": _UA}
        if _DOI_PATTERN.match(query.strip()):
            resp = requests.get(
                f"https://api.crossref.org/works/{query.strip()}",
                headers=headers,
                timeout=15,
            )
            resp.raise_for_status()
            msg = resp.json().get("message", {})
            title = (msg.get("title") or [""])[0]
            doi = msg.get("DOI", "")
            publisher = msg.get("publisher", "")
            year = str(msg.get("created", {}).get("date-parts", [[0]])[0][0])
            cited = msg.get("is-referenced-by-count", 0)
            item = {
                "title": title,
                "doi": doi,
                "publisher": publisher,
                "year": year,
                "cited": str(cited),
            }
            return _fmt_items([item], [
                ("DOI", "doi"),
                ("发布者", "publisher"),
                ("年份", "year"),
                ("被引", "cited"),
            ])
        else:
            resp = requests.get(
                "https://api.crossref.org/works",
                params={"query": query, "rows": min(limit, 100)},
                headers=headers,
                timeout=20,
            )
            resp.raise_for_status()
            items_raw = resp.json().get("message", {}).get("items", [])
            items: list[dict] = []
            for w in items_raw:
                title = (w.get("title") or [""])[0]
                doi = w.get("DOI", "")
                publisher = w.get("publisher", "")
                year = str(w.get("created", {}).get("date-parts", [[0]])[0][0])
                cited = w.get("is-referenced-by-count", 0)
                url = f"https://doi.org/{doi}" if doi else ""
                items.append({
                    "title": title,
                    "doi": doi,
                    "publisher": publisher,
                    "year": year,
                    "cited": str(cited),
                    "url": url,
                })
            return _fmt_items(items[:limit], [
                ("DOI", "doi"),
                ("发布者", "publisher"),
                ("年份", "year"),
                ("被引", "cited"),
            ])
    except Exception as e:
        return f"CrossRef 搜索失败: {e}"


# ── search_europe_pmc ─────────────────────────────────────────────────────────

@tool
def search_europe_pmc(query: str, limit: int = 10) -> str:
    """搜索 Europe PMC 生物医学文献库。

    query: 搜索关键词（英文效果更好）
    limit: 返回结果数（默认 10）

    覆盖 PubMed 和生命科学领域预印本全文。
    """
    try:
        resp = requests.get(
            "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
            params={
                "query": query,
                "format": "json",
                "pageSize": min(limit, 100),
                "resultType": "core",
            },
            headers={"User-Agent": _UA},
            timeout=20,
        )
        resp.raise_for_status()
        results = resp.json().get("resultList", {}).get("result", [])
        if not results:
            return "没有找到相关文献。"
        items: list[dict] = []
        for r in results:
            title = r.get("title", "")
            authors = r.get("authorString", "")
            year = r.get("pubYear", "")
            journal = r.get("journalTitle", "")
            doi = r.get("doi", "")
            abstract = (r.get("abstractText") or "")[:300]
            url = f"https://europepmc.org/article/MED/{r.get('id', '')}" if r.get("id") else ""
            items.append({
                "title": title,
                "authors": authors,
                "year": str(year),
                "journal": journal,
                "doi": doi,
                "abstract": abstract,
                "url": url,
            })
        return _fmt_items(items[:limit], [
            ("期刊", "journal"),
            ("年份", "year"),
            ("DOI", "doi"),
            ("作者", "authors"),
            ("摘要", "abstract"),
        ])
    except Exception as e:
        return f"Europe PMC 搜索失败: {e}"


# ── get_world_bank_indicator ──────────────────────────────────────────────────

# 常用 indicator cheat sheet（Agent 可通过 docstring 找到正确代码）
_WB_INDICATORS: dict[str, str] = {
    # 经济
    "GDP": "NY.GDP.MKTP.CD",
    "GDP per capita": "NY.GDP.PCAP.CD",
    "GDP growth": "NY.GDP.MKTP.KD.ZG",
    "Inflation": "FP.CPI.TOTL.ZG",
    "Trade balance": "NE.RSB.GNFS.CN",
    "Exports": "NE.EXP.GNFS.CD",
    "Imports": "NE.IMP.GNFS.CD",
    "FDI": "BX.KLT.DINV.CD.WD",
    # 人口与社会
    "Population": "SP.POP.TOTL",
    "Population growth": "SP.POP.GROW",
    "Urban population": "SP.URB.TOTL.IN.ZS",
    "Life expectancy": "SP.DYN.LE00.IN",
    "Literacy rate": "SE.ADT.LITR.ZS",
    "Unemployment": "SL.UEM.TOTL.ZS",
    # 环境
    "CO2 emissions per capita": "EN.ATM.CO2E.PC",
    "CO2 emissions total": "EN.ATM.CO2E.KT",
    "Forest area": "AG.LND.FRST.ZS",
    "Renewable energy": "EG.FEC.RNEW.ZS",
    # 教育
    "School enrollment primary": "SE.PRM.ENRR",
    "School enrollment secondary": "SE.SEC.ENRR",
    "Education spending": "SE.XPD.TOTL.GD.ZS",
    # 科技
    "R&D spending": "GB.XPD.RSDV.GD.ZS",
    "Internet users": "IT.NET.USER.ZS",
    "Patent applications": "IP.PAT.RESD",
}


@tool
def get_world_bank_indicator(
    indicator_code: str = "NY.GDP.MKTP.CD",
    country_code: str = "CN",
    num_years: int = 10,
) -> str:
    """获取世界银行国家发展指标数据。

    indicator_code: 指标代码（默认 NY.GDP.MKTP.CD = GDP）。
                    GDP: NY.GDP.MKTP.CD
                    GDP per capita: NY.GDP.PCAP.CD
                    GDP growth: NY.GDP.MKTP.KD.ZG
                    Inflation: FP.CPI.TOTL.ZG
                    Population: SP.POP.TOTL
                    Population growth: SP.POP.GROW
                    Urban population: SP.URB.TOTL.IN.ZS
                    Life expectancy: SP.DYN.LE00.IN
                    Literacy rate: SE.ADT.LITR.ZS
                    Unemployment: SL.UEM.TOTL.ZS
                    CO2 emissions per capita: EN.ATM.CO2E.PC
                    CO2 emissions total: EN.ATM.CO2E.KT
                    Forest area: AG.LND.FRST.ZS
                    Renewable energy: EG.FEC.RNEW.ZS
                    School enrollment primary: SE.PRM.ENRR
                    School enrollment secondary: SE.SEC.ENRR
                    R&D spending: GB.XPD.RSDV.GD.ZS
                    Internet users: IT.NET.USER.ZS
                    Patent applications: IP.PAT.RESD
    country_code: ISO 3166-1 alpha-2 国家代码（默认 CN = 中国）
                  常用: CN=中国, US=美国, JP=日本, DE=德国, GB=英国, IN=印度
    num_years:    返回最近 N 年数据（默认 10）
    """
    code = indicator_code
    if code in _WB_INDICATORS:
        code = _WB_INDICATORS[code]
    elif code.upper() in _WB_INDICATORS:
        code = _WB_INDICATORS[code.upper()]
    elif code.lower() in _WB_INDICATORS:
        code = _WB_INDICATORS[code.lower()]

    try:
        resp = requests.get(
            f"https://api.worldbank.org/v2/country/{country_code.upper()}/indicator/{code}",
            params={
                "format": "json",
                "mrv": num_years,
                "per_page": min(num_years, 100),
            },
            headers={"User-Agent": _UA},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        if len(data) < 2 or not data[1]:
            return f"未找到 {country_code.upper()} 的 {code} 数据。"
        metadata = data[0]
        records: list[dict] = data[1]
        indicator_name = metadata.get("indicator", {}).get("value", code)
        country_name = metadata.get("country", {}).get("value", country_code)
        records.sort(key=lambda r: r.get("date", ""), reverse=True)

        lines = [f"**{indicator_name}** — {country_name}"]
        for r in records:
            date = r.get("date", "")
            value = r.get("value")
            if value is not None:
                lines.append(f"  {date}: {value:,.2f}" if isinstance(value, (int, float)) else f"  {date}: {value}")
            else:
                lines.append(f"  {date}: (无数据)")
        return "\n".join(lines)
    except Exception as e:
        return f"World Bank 查询失败: {e}"


# ── 工具列表 ──────────────────────────────────────────────────────────────────

__all__ = [
    "search_datacite",
    "search_openalex",
    "save_data_file",
    "search_semantic_scholar",
    "search_crossref",
    "search_europe_pmc",
    "get_world_bank_indicator",
]



_ACADEMIC_SOURCES = {
    "openalex": (search_openalex, "per_page"),
    "crossref": (search_crossref, "limit"),
    "datacite": (search_datacite, "page_size"),
    "semantic_scholar": (search_semantic_scholar, "limit"),
    "europe_pmc": (search_europe_pmc, "limit"),
}


@tool
def search_academic(query: str, source: str = "openalex", limit: int = 10) -> str:
    """跨学术库检索论文、数据集与文献；用 source 切换库，其余参数一致。

    source 取值：openalex（全学科，默认）、crossref（DOI/引用/期刊）、
    datacite（研究数据集）、semantic_scholar（跨学科含摘要）、
    europe_pmc（生物医学）。需要多个库时分别调用。
    """
    key = (source or "openalex").strip().casefold().replace("-", "_")
    entry = _ACADEMIC_SOURCES.get(key)
    if entry is None:
        return f"未知 source '{source}'。可用：{', '.join(_ACADEMIC_SOURCES)}"
    func, limit_param = entry
    try:
        return func.func(query=query, **{limit_param: limit})
    except Exception as e:
        return f"ERROR: {e}"
