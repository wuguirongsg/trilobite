"""本地 ZIM 知识库 Agent 工具。"""

from __future__ import annotations

from urllib.parse import quote

from langchain_core.tools import tool


@tool
def search_local_kb(query: str) -> str:
    """在本地已导入的离线百科/知识库（Kiwix ZIM 归档）中做全文检索。

    适用于查询 Wikipedia 等离线资料、核对事实、查找背景知识。
    返回 book_id 与 path，可传给 read_local_kb_article 读取全文。

    query: 检索关键词或短语。
    """
    from inknote_agent.rag.zim_library import ZimLibrary

    library = ZimLibrary.get()
    books = library.list_books()
    if not books:
        return "当前未注册任何 ZIM 知识库。请在设置 → 本地知识库中添加 .zim 文件。"

    searchable = [book for book in books if book.has_fulltext_index]
    if not searchable:
        return "已注册的 ZIM 书目均不含全文索引，无法进行检索，但仍可浏览主页。"

    try:
        results = library.search(query, k=5)
    except Exception as exc:
        return f"检索失败：{exc}"

    if not results:
        return "本地知识库未找到相关内容。"

    blocks = [
        (
            f"【{hit['book_title']} / {hit['title']}】\n"
            f"book_id={hit['book_id']}\n"
            f"path={hit['path']}\n"
            f"在参考面板打开：[打开来源](inknote://kb/{quote(str(hit['book_id']))}/{quote(str(hit['path']), safe='/')})\n"
            f"{hit.get('snippet') or hit['title']}"
        )
        for hit in results
    ]
    return "\n\n---\n\n".join(blocks)


@tool
def read_local_kb_article(book_id: str, path: str) -> str:
    """读取本地 ZIM 知识库中的单篇文章正文（纯文本）。

    book_id/path 来自 search_local_kb 的返回结果。
    """
    from inknote_agent.rag.zim_library import ZimLibrary

    library = ZimLibrary.get()
    if library.get_book(book_id) is None:
        return f"未知 book_id：{book_id}"

    try:
        text = library.get_entry_text(book_id, path)
    except Exception as exc:
        return f"读取失败：{exc}"

    stripped = text.strip()
    if not stripped:
        return "文章内容为空或无法解析为文本。"
    return (
        f"来源链接：[在参考面板打开](inknote://kb/{quote(book_id)}/{quote(path, safe='/')})\n\n"
        f"{stripped}"
    )


ZIM_TOOLS = [search_local_kb, read_local_kb_article]
