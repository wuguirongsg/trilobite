"""GraphStore 实体间关系写入的回归测试。

覆盖此前的 Bug：关系端点类型不符合 REL TABLE schema 时（如 PART_OF
从 Other 出发），LadybugDB 抛 Binder exception 导致该笔记的全部关系
写入中断。修复后应降级为 RELATES_TO 并继续写入其余关系。
"""

import pytest

from inknote_agent.rag.graph_store import GraphStore


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("INKNOTE_VAULT_PATH", str(tmp_path))
    return GraphStore()


ENTITIES = [
    {"id": "platform_openrouter", "name": "OpenRouter", "type": "Other",
     "subtype_label": "platform"},
    {"id": "platform_groq", "name": "Groq", "type": "Other",
     "subtype_label": "platform"},
    {"id": "concept_free_tier", "name": "免费额度", "type": "Concept"},
    {"id": "person_alice", "name": "Alice", "type": "Person"},
    {"id": "work_paper", "name": "Some Paper", "type": "Work"},
]

RELATIONS = [
    # 合法：Person → Work
    {"from_entity_id": "person_alice", "to_entity_id": "work_paper",
     "type": "AUTHORED", "confidence": 0.9},
    # 非法组合：PART_OF 不允许 Other → Concept，应降级为 RELATES_TO
    {"from_entity_id": "platform_openrouter", "to_entity_id": "concept_free_tier",
     "type": "PART_OF", "confidence": 0.8},
    # 合法：RELATES_TO 允许任意组合
    {"from_entity_id": "platform_openrouter", "to_entity_id": "platform_groq",
     "type": "RELATES_TO", "confidence": 0.7},
]


def test_mismatched_relation_downgrades_without_blocking_others(store):
    store.index_note_entities("note1.md", "测试笔记", ENTITIES, RELATIONS)

    data = store.get_note_entities("note1.md")
    assert len(data["entities"]) == len(ENTITIES)

    rels = {(r["from_id"], r["type"], r["to_id"]) for r in data["relations"]}
    assert rels == {
        ("person_alice", "AUTHORED", "work_paper"),
        # PART_OF 被降级为 RELATES_TO 而不是丢失
        ("platform_openrouter", "RELATES_TO", "concept_free_tier"),
        ("platform_openrouter", "RELATES_TO", "platform_groq"),
    }


def test_reindex_is_idempotent(store):
    store.index_note_entities("note1.md", "测试笔记", ENTITIES, RELATIONS)
    store.index_note_entities("note1.md", "测试笔记", ENTITIES, RELATIONS)

    data = store.get_note_entities("note1.md")
    assert len(data["entities"]) == len(ENTITIES)
    assert len(data["relations"]) == 3
