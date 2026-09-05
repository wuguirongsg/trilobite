"""Agent 知识图谱查询工具（Direction C — 5 个只读工具）。

全部通过 GraphStore 的只读连接执行，不支持写操作。
工具分级：note_graph_status / search_entities / get_related_notes 可用于 light+ 档，
get_entity_profile / query_graph_cypher 仅 full 档（需要较强查询构造能力）。
"""

from __future__ import annotations

import json

from langchain_core.tools import tool


def _store():
    from inknote_agent.rag.graph_store import GraphStore
    return GraphStore.get()


# ── Tool 1: Note graph status ──────────────────────────────────────────────────

@tool
def note_graph_status(note_id: str) -> str:
    """检查某篇笔记是否已生成知识图谱，返回实体和关系数量。

    note_id: 笔记的完整路径 ID（从 list_notes 返回的 path 字段或 read_note 返回的元数据中获取）。
             注意是路径字符串如 "研究/AI技术发展.md"，不是标题。

    返回值示例：{"has_graph": true, "entity_count": 12, "relation_count": 18}
    如果没有生成过图谱，has_graph 为 false。图谱需要用户在右侧面板手动点击「生成图谱」才有数据。
    只有用户为某篇笔记生成过图谱，该笔记的图谱数据才存在。
    """
    try:
        status = _store().note_graph_status(note_id)
        return json.dumps(status, ensure_ascii=False)
    except Exception as exc:
        return f"查询图谱状态失败: {exc}"


# ── Tool 2: Search entities by name ────────────────────────────────────────────

@tool
def search_entities(name: str) -> str:
    """在知识图谱中模糊搜索实体。搜索范围是所有已生成图谱的笔记，不限于单篇。

    name: 实体名称关键词（如 "Heidegger"、"机器学习"、"递归"）
         支持部分匹配，返回 id、name、type、subtype_label、source_quote。

    当用户问"帮我找关于 X 的实体"或"有哪些实体提到了 Y"时使用。
    如果返回空，说明没有任何已生成图谱的笔记包含该名称的实体——可能该笔记尚未生成图谱。
    """
    try:
        results = _store().search_entities_by_name(name)
        if not results:
            return f"未找到包含 '{name}' 的实体。你可以尝试用其他关键词，或先用 note_graph_status 确认该笔记已生成图谱。"
        return json.dumps(results[:15], ensure_ascii=False, indent=2)
    except Exception as exc:
        return f"实体搜索失败: {exc}"


# ── Tool 3: Get entity profile ─────────────────────────────────────────────────

@tool
def get_entity_profile(entity_name: str) -> str:
    """获取某个实体的完整画像，包括：类型、原文引用、所有关系、出现在哪些笔记中。

    entity_name: 实体名称（精确匹配，先从 search_entities 获取准确名称）

    返回 JSON：{"entity": {...}, "relations": [...], "source_notes": [...]}
    适合在用户追问某个实体的细节时使用。
    """
    try:
        profile = _store().get_entity_profile(entity_name)
        if profile is None:
            return f"未找到名为 '{entity_name}' 的实体。先用 search_entities 确认名称是否正确。"
        return json.dumps(profile, ensure_ascii=False, indent=2)
    except Exception as exc:
        return f"获取实体画像失败: {exc}"


# ── Tool 4: Get related notes ──────────────────────────────────────────────────

@tool
def get_related_notes(note_id: str) -> str:
    """查找与指定笔记共享知识图谱实体的其他笔记，按共享实体数排序。

    note_id: 笔记 ID

    返回 JSON 数组，每项：{"note_id": "...", "title": "...", "shared_entities": N}
    适合用户问"这篇笔记和哪些笔记有关联"或需要做跨笔记研究时使用。
    """
    try:
        related = _store().get_related_note_ids(note_id)
        if not related:
            return f"笔记 {note_id} 暂无通过知识图谱关联的其他笔记。确认该笔记已生成图谱（用 note_graph_status）。"
        return json.dumps(related[:20], ensure_ascii=False, indent=2)
    except Exception as exc:
        return f"查询关联笔记失败: {exc}"


# ── Tool 5: Query graph with Cypher ────────────────────────────────────────────

_CYPHER_SCHEMA_HELP = """\
## 知识图谱 Schema

### 实体节点表（每张表字段相同）:
Person(id, name, source_note_ids[], source_quote, generation_focus, generated_at)
Concept(id, name, source_note_ids[], source_quote, generation_focus, generated_at)
Work(id, name, source_note_ids[], source_quote, generation_focus, generated_at)
Domain(id, name, source_note_ids[], source_quote, generation_focus, generated_at)
Term(id, name, source_note_ids[], source_quote, generation_focus, generated_at)
Event(id, name, source_note_ids[], source_quote, generation_focus, generated_at)
Other(id, name, subtype_label, source_note_ids[], source_quote, generation_focus, generated_at)

### 笔记节点表:
Note(note_id, title, generated_at)

### 关系表:
MENTIONS(Note → Any Entity) — 笔记提到某实体
AUTHORED(Person → Work) — 人物创作了著作
PART_OF(Concept/Term/Domain → Concept/Domain) — 部分-整体关系
CITES(Work → Work) — 文献引用
RELATES_TO(Any → Any) — 通用关系
CONTRASTS_WITH(Concept/Work → Concept/Work) — 对立/差异

### 常用查询示例:
1. 查找笔记的所有实体:
   MATCH (n:Note {note_id: 'xxx'})-[:MENTIONS]->(e) RETURN label(e), e.name, e.id

2. 查找两个实体间的关系路径:
   MATCH path = (a {name: 'X'})-[*1..3]-(b {name: 'Y'}) RETURN path LIMIT 10

3. 查找某实体的所有邻居:
   MATCH (a {name: 'X'})-[r]-(b) RETURN label(a), a.name, type(r), label(b), b.name LIMIT 30

4. 按类型统计实体:
   MATCH (n:Note {note_id: 'xxx'})-[:MENTIONS]->(e) RETURN label(e), count(*) ORDER BY count(*) DESC
"""


_QUERY_GRAPH_CYPHER_DESCRIPTION = """在知识图谱上执行只读 Cypher 查询。仅支持 MATCH 开头的查询，禁止写操作。

query: Cypher MATCH 查询语句（必须是只读的 MATCH 查询）

查询限制：最多返回 50 行，禁止 CREATE/DELETE/DROP/SET/MERGE/ALTER。

""" + _CYPHER_SCHEMA_HELP


@tool(description=_QUERY_GRAPH_CYPHER_DESCRIPTION)
def query_graph_cypher(query: str) -> str:
    """在知识图谱上执行只读 Cypher 查询。仅支持 MATCH 开头的查询，禁止写操作。"""

    try:
        results = _store().execute_readonly_cypher(query)
        if not results:
            return "(查询无结果)"
        return json.dumps(results, ensure_ascii=False, indent=2)
    except ValueError as exc:
        return f"Cypher 查询被拒绝: {exc}\n请检查查询是否符合只读要求，或尝试修改查询后重试。"
    except Exception as exc:
        return f"Cypher 查询执行异常: {exc}"


# ── Tool sets for tier-based loading ───────────────────────────────────────────

GRAPH_LIGHT_TOOLS = [note_graph_status, search_entities, get_related_notes]

GRAPH_FULL_EXTRA = [get_entity_profile, query_graph_cypher]
