"""LLM-based entity/relation extraction for single-note knowledge graph generation.

Takes note content and extracts entities (7 types: Person/Concept/Work/Domain/Term/
Event/Other) and relations via structured LLM output. Results are persisted to
GraphStore (LadybugDB-backed).

Architecture: Single LLM call with structured output (Pydantic JSON schema), no
LangGraph needed. Falls back to manual JSON parsing when the provider does not
support with_structured_output.
"""

from __future__ import annotations

import json
import logging
from typing import AsyncIterator, Optional

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field, ValidationError

from inknote_agent.core.llm import get_llm

logger = logging.getLogger(__name__)


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


_ENTITY_TYPES = frozenset({
    "Person", "Concept", "Work", "Domain", "Term", "Event", "Other",
})

_RELATION_TYPES = frozenset({
    "MENTIONS", "AUTHORED", "PART_OF", "CITES", "RELATES_TO", "CONTRASTS_WITH",
})


class EntityOutput(BaseModel):
    id: str = Field(
        description="Short unique identifier, e.g. 'person_heidegger' or 'concept_homo_ludens'. "
                    "Use lowercase alphanumeric with underscores.",
    )
    name: str = Field(description="Display name of the entity as it appears in the text.")
    type: str = Field(
        description="One of: Person, Concept, Work, Domain, Term, Event, Other.",
    )
    subtype_label: str = Field(
        default="",
        description="Only required when type is 'Other'. A short description of what kind of "
                    "entity this is (e.g. 'organization', 'location', 'animal'). Leave empty "
                    "for all other types.",
    )
    source_quote: str = Field(
        default="",
        description="A short verbatim excerpt from the note (max ~100 chars) that justifies "
                    "extracting this entity. Use actual text from the content.",
    )

    model_config = {"extra": "allow"}


class RelationOutput(BaseModel):
    from_id: str = Field(
        description="ID of the source entity (must be in the entities list).",
    )
    to_id: str = Field(
        description="ID of the target entity (must be in the entities list).",
    )
    type: str = Field(
        description="One of: AUTHORED, PART_OF, CITES, RELATES_TO, CONTRASTS_WITH.",
    )
    confidence: float = Field(
        ge=0.0,
        le=1.0,
        description="How certain you are about this relation, based on how explicitly the text "
                    "states it. 1.0 = directly stated, 0.5 = strongly implied, 0.3 = weak hint.",
    )
    evidence: str = Field(
        default="",
        description="A short verbatim excerpt (max ~150 chars) from the note that supports "
                    "this relation. Use actual text from the content.",
    )

    model_config = {"extra": "allow"}


class ExtractionResult(BaseModel):
    entities: list[EntityOutput] = Field(
        default_factory=list,
        description="All entities found in the note. Limit to 30 entities maximum — prefer "
                    "quality and distinctiveness over quantity.",
    )
    relations: list[RelationOutput] = Field(
        default_factory=list,
        description="Semantic relations between extracted entities (entity-to-entity only). "
                    "Limit to 50 relations maximum.",
    )

    model_config = {"extra": "allow"}


class EntityOnlyResult(BaseModel):
    entities: list[EntityOutput] = Field(default_factory=list)


class RelationOnlyResult(BaseModel):
    relations: list[RelationOutput] = Field(default_factory=list)


_SYSTEM_PROMPT_TEMPLATE = """\
You are a knowledge graph extraction engine. Your task is to read a note carefully \
and extract key entities and relationships.

## Entity Types

Choose the best-fitting type for each entity:

| Type    | Description                    | Examples                                  |
|---------|--------------------------------|-------------------------------------------|
| **Person**  | A human individual or group    | Heidegger, Shakespeare, the Beatles        |
| **Concept** | Abstract idea, theory, notion  | phenomenology, recursion, game theory      |
| **Work**    | Book/article/publication/art   | "Being and Time", "Hamlet", "The Republic" |
| **Domain**  | Discipline/field/civilization  | Philosophy, Ancient Greece, Computer Science |
| **Term**    | Specialized method/tool/term   | Dasein, hermeneutic circle, O-notation     |
| **Event**   | Specific historical occurrence | WWII, French Revolution, iPhone launch     |
| **Other**   | Fallback — anything else       | set subtype_label with a short description |

**Rules for entity extraction**:
- Only extract entities explicitly named or strongly implied in the text.
- Each entity must have a unique short `id` (lowercase with underscores, e.g. \
"person_heidegger", "concept_dasein", "work_being_and_time").
- For each entity, copy a short quote from the note as `source_quote` to justify its extraction.
- **Limit to 30 entities maximum.** Focus on the most important and distinctive ones.
- If nothing fits the types above, use "Other" and fill `subtype_label` \
(e.g. "organization", "location", "software", "animal").
- Do NOT create entities for every proper noun — only for concepts/people/works \
that carry meaningful information in this context.

## Relation Types

| Type              | Description                                                     | Allowed entity types                          | Example                                      |
|-------------------|-----------------------------------------------------------------|-----------------------------------------------|----------------------------------------------|
| **AUTHORED**       | A Person created/wrote a Work.                                  | Person → Work only                            | person_heidegger → AUTHORED → work_being_and_time |
| **PART_OF**        | A Concept/Term/Domain is part of a larger Concept/Domain.       | Concept/Term/Domain → Concept/Domain only     | term_dasein → PART_OF → concept_phenomenology |
| **CITES**          | A Work references/cites another Work.                           | Work → Work only                              | work_article_2023 → CITES → work_foundational_paper |
| **RELATES_TO**     | General weak relationship. Use when uncertain.                  | any → any                                     | concept_a → RELATES_TO → concept_b           |
| **CONTRASTS_WITH** | Two concepts/works oppose or differ.                            | Concept/Work → Concept/Work only              | concept_empiricism → CONTRASTS_WITH → concept_rationalism |

**Rules for relation extraction**:
- Extract **entity-to-entity** relations only. Do NOT output note-to-entity relations.
- Both `from_id` and `to_id` must refer to entities in your `entities` list (use exact `id` values).
- Prioritize meaningful semantic links: who wrote what, what belongs to what, what cites what, \
what contrasts with what. Avoid trivial "both mentioned in the same note" links.
- Each relation must include a short `evidence` quote from the text.
- Rate `confidence`: 1.0 = directly stated, 0.6–0.8 = clearly implied, \
0.3–0.5 = weak hint, 0.0–0.2 = speculative (avoid).
- Aim for at least a few entity-to-entity relations when the note discusses how concepts, \
people, works, or platforms relate to each other.
- **Limit to 50 relations maximum.**

## Important

- Extract only what is explicitly present or strongly implied in the text. \
Do not invent entities or relations from outside knowledge.
- Prefer precision over recall — fewer high-quality extractions are better than \
many noisy ones.
- Every `id` in relations must match an `id` in the entities list.
- Write `source_quote` and `evidence` using real text from the note content.

## Output Format

You MUST output a single JSON object:

```json
{
  "entities": [
    {
      "id": "person_alice",
      "name": "Alice",
      "type": "Person",
      "subtype_label": "",
      "source_quote": "Alice was a mathematician..."
    }
  ],
  "relations": [
    {
      "from_id": "person_heidegger",
      "to_id": "work_being_and_time",
      "type": "AUTHORED",
      "confidence": 0.95,
      "evidence": "Heidegger's Being and Time..."
    }
  ]
}
```

Output ONLY the JSON — no markdown, no explanation, no "```json" wrapper.
"""

_ENTITY_ONLY_PROMPT = """\
You are a knowledge graph entity extraction engine. Read the note and extract key entities.

## Entity Types

| Type    | Description                    | Examples                                  |
|---------|--------------------------------|-------------------------------------------|
| **Person**  | A human individual or group    | Heidegger, Shakespeare, the Beatles        |
| **Concept** | Abstract idea, theory, notion  | phenomenology, recursion, game theory      |
| **Work**    | Book/article/publication/art   | "Being and Time", "Hamlet", "The Republic" |
| **Domain**  | Discipline/field/civilization  | Philosophy, Ancient Greece, Computer Science |
| **Term**    | Specialized method/tool/term   | Dasein, hermeneutic circle, O-notation     |
| **Event**   | Specific historical occurrence | WWII, French Revolution, iPhone launch     |
| **Other**   | Fallback — anything else       | set subtype_label with a short description |

**Rules**:
- Only extract entities explicitly named or strongly implied.
- Each entity needs a unique lowercase id (e.g. "person_heidegger").
- Include a `source_quote` from the note for each entity.
- **Limit to 30 entities.** Focus on the most important ones.
- Do not invent entities from outside knowledge.

## Output a JSON object with an "entities" array:

```json
{"entities": [{"id": "...", "name": "...", "type": "...", "source_quote": "..."}]}
```

Output ONLY the JSON — no markdown, no explanation.
"""

_RELATION_ONLY_PROMPT = """\
You are a knowledge graph relation extraction engine. Given a note and the entities \
already extracted from it, identify semantic relationships between the entities.

## Relation Types

| Type              | Allowed endpoints              |
|-------------------|--------------------------------|
| AUTHORED          | Person → Work only             |
| PART_OF           | Concept/Term/Domain → Concept/Domain |
| CITES             | Work → Work only               |
| RELATES_TO        | any → any                      |
| CONTRASTS_WITH    | Concept/Work → Concept/Work    |

**Rules**:
- Only create relations between entities in the provided entities list.
- Use exact entity `id` values for from_id and to_id.
- Respect the allowed endpoint types — mismatch → use RELATES_TO instead.
- Each relation must include a short `evidence` quote from the note text.
- Rate `confidence`: 1.0 = directly stated, 0.6–0.8 = clearly implied, 0.3–0.5 = weak hint.
- Prioritize meaningful semantic links. **Limit to 50 relations.**
- Do not invent relations from outside knowledge.

## Provided Entities (use these exact IDs):

{entity_context}

## Output a JSON object with a "relations" array:

```json
{"relations": [{"from_id": "...", "to_id": "...", "type": "...", "confidence": 0.9, "evidence": "..."}]}
```

Output ONLY the JSON — no markdown, no explanation.
"""


def _system_prompt(generation_focus: Optional[str] = None) -> str:
    prompt = _SYSTEM_PROMPT_TEMPLATE

    if generation_focus and generation_focus.strip():
        prompt += (
            "\n\n**Focus instruction from the user**: Pay special attention to: "
            f"{generation_focus.strip()}\n"
            "This affects extraction priority but does NOT change the allowed entity "
            "or relation types listed above."
        )

    return prompt


def _user_prompt(title: str, content: str) -> str:
    truncated = content if len(content) <= 12_000 else content[:12_000] + "\n\n[Content truncated due to length]"
    return (
        f"## Note Title: {title}\n\n"
        f"## Note Content:\n\n"
        f"{truncated}\n\n"
        "Extract entities and relations from the note above. "
        "Return a structured JSON object with 'entities' and 'relations' arrays."
    )


def _extract_json_block(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        lines = t.splitlines()
        if lines and lines[0].strip().startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        t = "\n".join(lines).strip()
    return t


def _repair_llm_json(json_str: str) -> str:
    """Normalize common LLM field-name mistakes before Pydantic validation."""
    try:
        data = json.loads(json_str)
    except json.JSONDecodeError:
        return json_str

    # Entity fields: label → name, source → source_quote
    entity_remap = {"label": "name", "source": "source_quote"}
    # Relation fields: from → from_id, to → to_id, relationship/relation → type
    relation_remap = {"from": "from_id", "to": "to_id", "relationship": "type", "relation": "type"}

    for ent in data.get("entities", []):
        if isinstance(ent, dict):
            for old_k, new_k in entity_remap.items():
                if old_k in ent and new_k not in ent:
                    ent[new_k] = ent.pop(old_k)

    for rel in data.get("relations", []):
        if isinstance(rel, dict):
            for old_k, new_k in relation_remap.items():
                if old_k in rel and new_k not in rel:
                    rel[new_k] = rel.pop(old_k)

    return json.dumps(data, ensure_ascii=False)


async def _parse_fallback_response(content: str) -> ExtractionResult:
    json_str = _repair_llm_json(_extract_json_block(content))
    return ExtractionResult.model_validate_json(json_str)


def _validate_entities(entities: list[EntityOutput]) -> list[str]:
    warnings: list[str] = []
    seen_ids: set[str] = set()
    for entity in entities:
        if entity.type not in _ENTITY_TYPES:
            warnings.append(
                f"Entity '{entity.id}' has invalid type '{entity.type}'. "
                f"Must be one of: {', '.join(sorted(_ENTITY_TYPES))}"
            )
        if entity.type == "Other" and not entity.subtype_label.strip():
            warnings.append(
                f"Entity '{entity.id}' has type 'Other' but no subtype_label."
            )
        if entity.type != "Other" and entity.subtype_label.strip():
            entity.subtype_label = ""  # silently drop — harmless LLM addition
        if entity.id in seen_ids:
            warnings.append(f"Duplicate entity id: '{entity.id}'")
        seen_ids.add(entity.id)
    return warnings


def _validate_relations(
    relations: list[RelationOutput],
    entity_ids: set[str],
) -> list[str]:
    warnings: list[str] = []
    for rel in relations:
        if rel.type not in _RELATION_TYPES:
            warnings.append(
                f"Relation {rel.from_id}→{rel.to_id} has invalid type '{rel.type}'. "
                f"Must be one of: {', '.join(sorted(_RELATION_TYPES))}"
            )
        if rel.type == "MENTIONS":
            warnings.append(
                f"Relation {rel.from_id}→{rel.to_id}: MENTIONS is not allowed; "
                "use entity-to-entity relations only"
            )
        if rel.from_id not in entity_ids:
            warnings.append(
                f"Relation {rel.type}: from_id '{rel.from_id}' not found in entities"
            )
        if rel.to_id not in entity_ids:
            warnings.append(
                f"Relation {rel.type}: to_id '{rel.to_id}' not found in entities"
            )
        if not (0.0 <= rel.confidence <= 1.0):
            warnings.append(
                f"Relation {rel.from_id}→{rel.to_id} has confidence {rel.confidence} "
                f"(must be 0.0–1.0)"
            )
    return warnings


def _enforce_limits(
    result: ExtractionResult,
    max_entities: int = 30,
    max_relations: int = 50,
) -> ExtractionResult:
    if len(result.entities) > max_entities:
        logger.warning(
            "LLM returned %d entities, trimming to %d", len(result.entities), max_entities,
        )
        kept_entities = result.entities[:max_entities]
        kept_ids = {e.id for e in kept_entities}
        filtered_relations = [
            r for r in result.relations[:max_relations]
            if r.from_id in kept_ids and r.to_id in kept_ids
        ]
        return ExtractionResult(entities=kept_entities, relations=filtered_relations)

    if len(result.relations) > max_relations:
        logger.warning(
            "LLM returned %d relations, trimming to %d", len(result.relations), max_relations,
        )
        return ExtractionResult(
            entities=result.entities,
            relations=result.relations[:max_relations],
        )

    return result


async def _extract_structured(llm, messages: list) -> ExtractionResult:
    structured_llm = llm.with_structured_output(ExtractionResult)
    result = await structured_llm.ainvoke(messages)
    if isinstance(result, ExtractionResult):
        return result
    if isinstance(result, dict):
        return ExtractionResult.model_validate(result)
    raise TypeError(f"Unexpected structured output type: {type(result)}")


async def _extract_json_fallback(llm, messages: list) -> ExtractionResult:
    response = await llm.ainvoke(messages)
    content = response.content if hasattr(response, "content") else str(response)
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(item.get("text", ""))
            else:
                parts.append(str(item))
        content = "".join(parts)

    return await _parse_fallback_response(str(content))


async def _extract_entities_only(
    title: str,
    content: str,
    generation_focus: Optional[str] = None,
) -> list[EntityOutput]:
    """Phase 1: extract entities only, returns list of entities."""
    llm = get_llm()
    system_prompt = _ENTITY_ONLY_PROMPT
    if generation_focus and generation_focus.strip():
        system_prompt += (
            f"\n\n**Focus instruction**: {generation_focus.strip()}\n"
            "Prioritize entities related to this focus area."
        )
    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=_user_prompt(title, content)),
    ]

    entities: list[EntityOutput] = []
    try:
        structured_llm = llm.with_structured_output(EntityOnlyResult)
        result = await structured_llm.ainvoke(messages)
        if isinstance(result, EntityOnlyResult):
            entities = result.entities
        elif isinstance(result, dict):
            entities = EntityOnlyResult.model_validate(result).entities
    except Exception as exc:
        logger.debug("Entity structured_output failed: %s — falling back to JSON", exc)
        response = await llm.ainvoke(messages)
        resp_content = response.content if hasattr(response, "content") else str(response)
        if isinstance(resp_content, list):
            parts = []
            for item in resp_content:
                if isinstance(item, dict) and item.get("type") == "text":
                    parts.append(item.get("text", ""))
                else:
                    parts.append(str(item))
            resp_content = "".join(parts)
        json_str = _repair_llm_json(_extract_json_block(str(resp_content)))
        try:
            data = json.loads(json_str)
            raw_entities = data.get("entities", data) if isinstance(data, dict) else data
            if isinstance(raw_entities, list):
                entities = [EntityOutput.model_validate(e) for e in raw_entities]
        except (json.JSONDecodeError, ValidationError) as e:
            logger.warning("Entity JSON fallback failed: %s", e)

    valid = [e for e in entities if e.type in _ENTITY_TYPES]
    return valid[:30]


async def _extract_relations_only(
    title: str,
    content: str,
    entities: list[EntityOutput],
    generation_focus: Optional[str] = None,
) -> list[RelationOutput]:
    """Phase 2: extract relations between the already-extracted entities."""
    llm = get_llm()
    entity_lines = [
        f"  {e.id}: {e.name} (type={e.type})" for e in entities
    ]
    entity_context = "\n".join(entity_lines)
    system_prompt = _RELATION_ONLY_PROMPT.replace("{entity_context}", entity_context)
    if generation_focus and generation_focus.strip():
        system_prompt += (
            f"\n\n**Focus instruction**: {generation_focus.strip()}\n"
            "Prioritize relations related to this focus area."
        )
    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=_user_prompt(title, content)),
    ]

    relations: list[RelationOutput] = []
    entity_ids = {e.id for e in entities}
    try:
        structured_llm = llm.with_structured_output(RelationOnlyResult)
        result = await structured_llm.ainvoke(messages)
        if isinstance(result, RelationOnlyResult):
            relations = result.relations
        elif isinstance(result, dict):
            relations = RelationOnlyResult.model_validate(result).relations
    except Exception as exc:
        logger.debug("Relation structured_output failed: %s — falling back to JSON", exc)
        response = await llm.ainvoke(messages)
        resp_content = response.content if hasattr(response, "content") else str(response)
        if isinstance(resp_content, list):
            parts = []
            for item in resp_content:
                if isinstance(item, dict) and item.get("type") == "text":
                    parts.append(item.get("text", ""))
                else:
                    parts.append(str(item))
            resp_content = "".join(parts)
        json_str = _repair_llm_json(_extract_json_block(str(resp_content)))
        try:
            data = json.loads(json_str)
            raw_relations = data.get("relations", data) if isinstance(data, dict) else data
            if isinstance(raw_relations, list):
                relations = [
                    RelationOutput(
                        from_id=r.get("from_id", r.get("from", "")),
                        to_id=r.get("to_id", r.get("to", "")),
                        type=r.get("type", r.get("relation", r.get("relationship", "RELATES_TO"))),
                        confidence=float(r.get("confidence", 0.5)),
                        evidence=r.get("evidence", ""),
                    )
                    for r in raw_relations
                ]
        except (json.JSONDecodeError, ValidationError) as e:
            logger.warning("Relation JSON fallback failed: %s", e)

    valid = [
        r for r in relations
        if r.from_id in entity_ids and r.to_id in entity_ids
    ]
    return valid[:50]


def _post_process(raw: ExtractionResult, note_id: str) -> ExtractionResult:
    entity_warnings = _validate_entities(raw.entities)
    entity_ids = {e.id for e in raw.entities}
    relation_warnings = _validate_relations(raw.relations, entity_ids)

    for w in entity_warnings:
        logger.warning("Entity validation: %s", w)
    for w in relation_warnings:
        logger.warning("Relation validation: %s", w)

    entity_relations = [
        r for r in raw.relations
        if r.type != "MENTIONS"
        and r.from_id in entity_ids
        and r.to_id in entity_ids
    ]
    filtered = ExtractionResult(entities=raw.entities, relations=entity_relations)
    return _enforce_limits(filtered)


def _persist_to_graph_store(note_id: str, title: str, result: ExtractionResult) -> None:
    try:
        from inknote_agent.rag.graph_store import GraphStore  # noqa: F811
    except ImportError:
        logger.info("GraphStore module not available — skipping persistence for note %s", note_id)
        return

    try:
        store = GraphStore.get()
        store.index_note_entities(
            note_id,
            title,
            [e.model_dump() for e in result.entities],
            [
                {
                    "from_entity_id": r.from_id,
                    "to_entity_id": r.to_id,
                    "type": r.type,
                    "confidence": r.confidence,
                    "evidence": r.evidence,
                }
                for r in result.relations
            ],
        )
        logger.info(
            "Persisted %d entities and %d relations for note %s",
            len(result.entities),
            len(result.relations),
            note_id,
        )
    except Exception as exc:
        logger.warning(
            "GraphStore write failed for note %s: %s — extraction data is not persisted",
            note_id,
            exc,
        )


async def extract_note_graph(
    note_id: str,
    title: str,
    content: str,
    generation_focus: Optional[str] = None,
) -> AsyncIterator[str]:
    """Extract entities and relations from a single note using LLM.

    Uses a two-phase approach to give visible progress:
    1. Extract entities → yield entity names immediately
    2. Extract relations → yield relation counts
    3. Persist to graph store

    Yields SSE-formatted string events (``data: {json}\n\n``):
        {"type": "progress", "message": "..."}
        {"type": "entities", "count": N, "names": [...]}
        {"type": "relations", "count": N}
        {"type": "done"}
        {"type": "error", "message": "..."}
    """
    try:
        yield _sse({"type": "progress", "message": "正在读取笔记..."})

        if not content or not content.strip():
            logger.info("Note %s has no content, skipping extraction", note_id)
            yield _sse({"type": "done"})
            return

        # ── Phase 1: Extract entities ──────────────────────────────────────
        yield _sse({"type": "progress", "message": "正在识别实体..."})

        entities = await _extract_entities_only(title, content, generation_focus)

        entity_names = [
            {"name": e.name, "type": e.type, "id": e.id}
            for e in entities[:15]
        ]
        yield _sse({
            "type": "entities",
            "count": len(entities),
            "names": entity_names,
        })

        if not entities:
            yield _sse({"type": "progress", "message": "未发现实体，跳过关系分析。"})
            yield _sse({"type": "done"})
            return

        # ── Phase 2: Extract relations ─────────────────────────────────────
        yield _sse({
            "type": "progress",
            "message": f"已识别 {len(entities)} 个实体，正在分析它们之间的关系...",
        })

        relations = await _extract_relations_only(title, content, entities, generation_focus)

        yield _sse({
            "type": "relations",
            "count": len(relations),
        })

        # ── Persist ────────────────────────────────────────────────────────
        yield _sse({"type": "progress", "message": "正在保存到知识图谱..."})
        result = ExtractionResult(entities=entities, relations=relations)
        _persist_to_graph_store(note_id, title, result)

        yield _sse({"type": "done"})

    except Exception as exc:
        logger.exception("Graph extraction failed for note %s", note_id)
        yield _sse({"type": "error", "message": str(exc)})
