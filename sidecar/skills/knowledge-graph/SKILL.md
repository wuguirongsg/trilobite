---
name: knowledge-graph
description: "知识图谱 实体 关联笔记 Cypher 图谱查询 note_graph_status search_entities When user asks about entity relations, note graph, or knowledge graph links between notes."
version: "1.0.0"
---
## 知识图谱查询

> 图谱工具由 **graph 工具包**挂载。若「已加载工具包」中没有 graph，先调用 `load_tool_pack("graph")`；需要完整方法论时可 `load_skill("knowledge-graph")`。

**重要**：图谱是按单篇笔记生成的，**不存在 vault 级别的全局知识图谱**。每篇笔记需用户在右侧面板「图谱」Tab 手动点击「生成图谱」后才有数据。没有生成过图谱的笔记，所有图谱查询都会返回空。

当用户的问题涉及以下场景时，**应先调用图谱工具**再回答：
- 追问某个概念/人物/著作在笔记中的关联关系
- 询问「这篇笔记和其他笔记有什么关联」（需该笔记已生成图谱）
- 用户说「帮我查一下图谱」

### 标准使用流程

1. **先确认图谱存在**：用 `list_notes` 或 `read_note` 获取正确的 `note_id`（通常是笔记的文件路径），然后调 `note_graph_status(note_id)` 检查该笔记是否已生成图谱。
   - 若返回 `has_graph=false`，直接告知用户：「这篇笔记还没有生成知识图谱，请在右侧面板图谱 Tab 点击「生成图谱」」。
   - **不要猜测数据、不要编造关系、不要提任何「全局图谱」。**
2. **搜索实体**：确认图谱存在后，用 `search_entities(name)` 模糊搜索实体名称。
3. **查看实体详情 / 查关联笔记**：用 `get_entity_profile(entity_name)` 获取实体完整画像；用 `get_related_notes(note_id)` 找到共享实体的关联笔记。
4. **复杂查询**（full 档可用）：用 `query_graph_cypher` 写只读 `MATCH` 查询。

### 使用边界

- 用户**没有明确问及**图谱或跨笔记实体关系时，**不要主动**使用图谱工具。
- 图谱数据是**衍生索引**，结论应可回溯到具体笔记，不可作为唯一事实来源。
