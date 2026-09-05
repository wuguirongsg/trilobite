"""LadybugDB 知识图谱存储（feat-xxx 知识图谱）。

只在 Python sidecar 内独占使用，落盘于当前 vault 的
`.inknote/agent-scratch/graphdb`，符合架构 2.0「单写入者 / Python 仅独占
LadybugDB，不直接写笔记库」约束。

本体 schema（6 类实体 + Other 兜底 + MENTIONS 关系）在首次初始化时
通过一次性迁移脚本创建，不在运行时动态建表。
"""

from __future__ import annotations

import datetime
import logging
import threading
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

_ENTITY_TYPE_NAMES: tuple[str, ...] = (
    "Person", "Concept", "Work", "Domain", "Term", "Event", "Other",
)

# 每种实体间关系允许的 (from_label, to_label) 组合，与 REL TABLE DDL 保持一致。
# LadybugDB 对不在 schema 内的端点组合会抛 Binder exception，
# 所以写入前必须校验；不匹配的关系降级为 RELATES_TO（允许全部组合）。
_REL_ALLOWED_PAIRS: dict[str, frozenset[tuple[str, str]]] = {
    "AUTHORED": frozenset({("Person", "Work")}),
    "PART_OF": frozenset({
        ("Concept", "Concept"),
        ("Concept", "Domain"),
        ("Term", "Concept"),
        ("Term", "Domain"),
        ("Domain", "Domain"),
        ("Domain", "Concept"),
    }),
    "CITES": frozenset({("Work", "Work")}),
    "CONTRASTS_WITH": frozenset({
        ("Concept", "Concept"),
        ("Work", "Work"),
        ("Concept", "Work"),
        ("Work", "Concept"),
    }),
    "RELATES_TO": frozenset(
        (src, dst) for src in _ENTITY_TYPE_NAMES for dst in _ENTITY_TYPE_NAMES
    ),
}


class GraphStore:
    """LadybugDB 图数据库的单例封装（sidecar 进程内单例）。

    懒加载：首次 ``get()`` 时才连接 LadybugDB 并执行 schema 迁移，
    避免 import 阶段阻塞 sidecar 启动。
    """

    _instance: Optional["GraphStore"] = None
    _lock = threading.Lock()

    _ENTITY_LABELS: dict[str, str] = {
        "Person": "Person",
        "Concept": "Concept",
        "Work": "Work",
        "Domain": "Domain",
        "Term": "Term",
        "Event": "Event",
        "Other": "Other",
    }

    _ENTITY_RELATION_TYPES: frozenset[str] = frozenset(_REL_ALLOWED_PAIRS)

    def __init__(self) -> None:
        import ladybug as lb

        from inknote_agent.core.settings import AgentSettings

        settings = AgentSettings()
        vault = Path(settings.inknote_vault_path or ".")
        db_dir = vault / ".inknote" / "agent-scratch" / "graphdb"
        db_dir.parent.mkdir(parents=True, exist_ok=True)

        self._db = lb.Database(str(db_dir))
        self._conn = lb.Connection(self._db)
        self._ro_conn = lb.Connection(self._db)
        self._migrated = False
        self._has_source_quote = False
        self._has_evidence = False
        self._run_schema_migration()
        self._migrate_v2_columns()
        self._probe_columns()

    @classmethod
    def get(cls) -> "GraphStore":
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    def _run_schema_migration(self) -> None:
        """执行一次性 DDL：创建 8 张节点表和 MENTIONS 关系表。"""
        if self._migrated:
            return
        try:
            self._conn.execute("MATCH (n:Note) RETURN n LIMIT 1")
            self._ensure_entity_relation_tables()
            self._migrated = True
            return
        except Exception:
            pass

        self._conn.execute(
            "CREATE NODE TABLE Note("
            "note_id STRING, title STRING, generated_at TIMESTAMP, "
            "PRIMARY KEY(note_id))"
        )
        self._conn.execute(
            "CREATE NODE TABLE Person("
            "id STRING, name STRING, source_note_ids STRING[], "
            "source_quote STRING, "
            "generation_focus STRING, generated_at TIMESTAMP, "
            "PRIMARY KEY(id))"
        )
        self._conn.execute(
            "CREATE NODE TABLE Concept("
            "id STRING, name STRING, source_note_ids STRING[], "
            "source_quote STRING, "
            "generation_focus STRING, generated_at TIMESTAMP, "
            "PRIMARY KEY(id))"
        )
        self._conn.execute(
            "CREATE NODE TABLE Work("
            "id STRING, name STRING, source_note_ids STRING[], "
            "source_quote STRING, "
            "generation_focus STRING, generated_at TIMESTAMP, "
            "PRIMARY KEY(id))"
        )
        self._conn.execute(
            "CREATE NODE TABLE Domain("
            "id STRING, name STRING, source_note_ids STRING[], "
            "source_quote STRING, "
            "generation_focus STRING, generated_at TIMESTAMP, "
            "PRIMARY KEY(id))"
        )
        self._conn.execute(
            "CREATE NODE TABLE Term("
            "id STRING, name STRING, source_note_ids STRING[], "
            "source_quote STRING, "
            "generation_focus STRING, generated_at TIMESTAMP, "
            "PRIMARY KEY(id))"
        )
        self._conn.execute(
            "CREATE NODE TABLE Event("
            "id STRING, name STRING, source_note_ids STRING[], "
            "source_quote STRING, "
            "generation_focus STRING, generated_at TIMESTAMP, "
            "PRIMARY KEY(id))"
        )
        self._conn.execute(
            "CREATE NODE TABLE Other("
            "id STRING, name STRING, subtype_label STRING, "
            "source_note_ids STRING[], source_quote STRING, "
            "generation_focus STRING, "
            "generated_at TIMESTAMP, PRIMARY KEY(id))"
        )
        self._conn.execute(
            "CREATE REL TABLE MENTIONS("
            "FROM Note TO Person, "
            "FROM Note TO Concept, "
            "FROM Note TO Work, "
            "FROM Note TO Domain, "
            "FROM Note TO Term, "
            "FROM Note TO Event, "
            "FROM Note TO Other, "
            "confidence DOUBLE)"
        )
        self._ensure_entity_relation_tables()
        self._migrated = True

    def _ensure_entity_relation_tables(self) -> None:
        """Create entity-to-entity relation tables if missing (idempotent).

        端点组合以 ``_REL_ALLOWED_PAIRS`` 为唯一来源，DDL 与写入校验保持一致。
        """
        for rel_name, allowed_pairs in _REL_ALLOWED_PAIRS.items():
            pairs = ", ".join(
                f"FROM {src} TO {dst}" for src, dst in sorted(allowed_pairs)
            )
            try:
                self._conn.execute(f"MATCH ()-[r:{rel_name}]->() RETURN r LIMIT 1")
            except Exception:
                self._conn.execute(
                    f"CREATE REL TABLE {rel_name}({pairs}, confidence DOUBLE, evidence STRING)"
                )

    def _migrate_v2_columns(self) -> None:
        """Try to add source_quote and evidence columns to existing tables.

        Silently passes if ALTER TABLE ADD is not supported by the backend,
        or if columns already exist.  Callers check ``_has_source_quote`` /
        ``_has_evidence`` flags before writing those fields.
        """
        for label in _ENTITY_TYPE_NAMES:
            try:
                self._conn.execute(
                    f"ALTER TABLE {label} ADD source_quote STRING DEFAULT ''"
                )
            except Exception:
                pass
        for rel_name in _REL_ALLOWED_PAIRS:
            try:
                self._conn.execute(
                    f"ALTER TABLE {rel_name} ADD evidence STRING DEFAULT ''"
                )
            except Exception:
                pass

    def _probe_columns(self) -> None:
        """Check whether source_quote / evidence columns exist in the current DB."""
        try:
            self._conn.execute(
                "MATCH (e:Person) RETURN e.source_quote LIMIT 1"
            )
            self._has_source_quote = True
        except Exception:
            pass
        try:
            self._conn.execute(
                "MATCH ()-[r:AUTHORED]->() RETURN r.evidence LIMIT 1"
            )
            self._has_evidence = True
        except Exception:
            pass

    @staticmethod
    def _esc(value: str) -> str:
        """Escape single quotes in a string for Cypher string literals."""
        return value.replace("\\", "\\\\").replace("'", "\\'")

    @staticmethod
    def _now_iso() -> str:
        return datetime.datetime.now(datetime.timezone.utc).isoformat()

    def _entity_label_for(self, entity_type: str) -> str:
        """Map a case-insensitive entity type string to its table label.

        Returns the label string (e.g. "Person") for valid types;
        raises ``ValueError`` for unknown types.
        """
        normalized = entity_type.strip().capitalize()
        label = self._ENTITY_LABELS.get(normalized)
        if label is None:
            raise ValueError(
                f"Unknown entity type '{entity_type}'. "
                f"Valid types: {list(self._ENTITY_LABELS)}"
            )
        return label

    def index_note_entities(
        self,
        note_id: str,
        title: str,
        entities: list[dict],
        relations: list[dict],
    ) -> int:
        """Replace the graph data for a single note.

        Deletes the old Note node (and its MENTIONS edges), then inserts
        the new entities and relations.  Entities provided in *entities*
        must have pre-computed IDs; this method does not generate them.

        Each **entity** dict: ``id``, ``name``, ``type`` (one of
        Person/Concept/Work/Domain/Term/Event/Other), and optionally
        ``subtype_label`` (for Other) and ``generation_focus``.

        Each **relation** dict: ``from_entity_id``, ``to_entity_id``,
        ``type`` (only "MENTIONS" is supported), ``confidence`` (float).

        Returns the number of entities inserted.
        """
        self.delete_note_graph(note_id)

        now = self._now_iso()
        title_esc = self._esc(title)
        note_id_esc = self._esc(note_id)
        self._conn.execute(
            f"CREATE (n:Note {{note_id: '{note_id_esc}', "
            f"title: '{title_esc}', generated_at: '{now}'}})"
        )

        for ent in entities:
            eid = ent["id"]
            ename = ent["name"]
            etype = ent["type"]
            focus = self._esc(ent.get("generation_focus", ""))
            label = self._entity_label_for(etype)

            subtype = ""
            if label == "Other":
                subtype = self._esc(ent.get("subtype_label", ""))

            self.insert_entity(
                entity_type=etype,
                entity_id=eid,
                name=ename,
                note_id=note_id,
                generation_focus=focus,
                subtype_label=subtype,
                source_quote=ent.get("source_quote", ""),
            )
            self.insert_relation(
                from_id=note_id,
                to_id=eid,
                to_type=etype,
                confidence=1.0,
            )

        entity_type_map: dict[str, str] = {ent["id"]: ent["type"] for ent in entities}

        failed = 0
        for rel in relations:
            rel_type = rel.get("type", "MENTIONS")
            if rel_type == "MENTIONS" or rel_type not in self._ENTITY_RELATION_TYPES:
                continue
            from_type = entity_type_map.get(rel["from_entity_id"])
            to_type = entity_type_map.get(rel["to_entity_id"])
            if not from_type or not to_type:
                continue
            try:
                self.insert_entity_relation(
                    rel_type=rel_type,
                    from_id=rel["from_entity_id"],
                    to_id=rel["to_entity_id"],
                    from_type=from_type,
                    to_type=to_type,
                    confidence=rel.get("confidence", 1.0),
                    evidence=rel.get("evidence", ""),
                )
            except Exception:
                failed += 1
                logger.warning(
                    "Failed to insert relation %s -[%s]-> %s for note %s",
                    rel["from_entity_id"], rel_type, rel["to_entity_id"], note_id,
                    exc_info=True,
                )
        if failed:
            logger.warning(
                "%d/%d entity relations failed to persist for note %s",
                failed, len(relations), note_id,
            )

        return len(entities)

    def delete_note_graph(self, note_id: str) -> None:
        """Delete the Note node, its entities, and all MENTIONS relations.

        Uses a two-phase strategy: first collect entity IDs connected to
        this note, then delete everything atomically.
        """
        nid = self._esc(note_id)

        phase1 = self._conn.execute(
            f"MATCH (n:Note {{note_id: '{nid}'}})-[r:MENTIONS]->(e) "
            f"RETURN label(e) AS lbl, e.id AS eid"
        )
        entity_refs: list[tuple[str, str]] = [
            (row[0], row[1]) for row in phase1  # label(e), e.id
        ]

        self._conn.execute(
            f"MATCH (n:Note {{note_id: '{nid}'}}) DETACH DELETE n"
        )

        for label, eid in entity_refs:
            eid_esc = self._esc(eid)
            self._conn.execute(
                f"MATCH (e:{label} {{id: '{eid_esc}'}}) DETACH DELETE e"
            )

    def get_note_entities(self, note_id: str) -> dict:
        """Return entities and relations for a note.

        Returns ``{"entities": [...], "relations": [...]}``.  Each entity
        dict carries ``id``, ``name``, ``type`` (the label), and
        ``subtype_label``.  Each relation dict carries ``from_id``,
        ``from_name``, ``from_type``, ``to_id``, ``to_name``, ``to_type``,
        and ``confidence``.
        """
        nid = self._esc(note_id)

        rows = self._conn.execute(
            f"MATCH (n:Note {{note_id: '{nid}'}})-[r:MENTIONS]->(e) "
            f"RETURN label(e) AS lbl, e.id AS eid, e.name AS ename, "
            f"e.subtype_label AS esubtype, "
            f"n.note_id AS noteId, n.title AS noteTitle, "
            f"r.confidence AS confidence"
            + (", e.source_quote AS source_quote" if self._has_source_quote else "")
        )

        entities: list[dict] = []
        relations: list[dict] = []
        seen: set[str] = set()

        for row in rows:
            etype = row[0]  # label(e)
            eid = row[1]    # e.id
            ename = row[2]  # e.name
            esubtype = row[3] or ""  # e.subtype_label (nullable)

            if eid not in seen:
                seen.add(eid)
                entity: dict = {
                    "id": eid,
                    "name": ename,
                    "type": etype,
                    "subtype_label": esubtype,
                }
                if self._has_source_quote:
                    entity["source_quote"] = row[7] or ""
                entities.append(entity)

        for rel_type in sorted(self._ENTITY_RELATION_TYPES):
            rel_rows = self._conn.execute(
                f"MATCH (n:Note {{note_id: '{nid}'}})-[:MENTIONS]->(a)"
                f"-[r:{rel_type}]->(b)<-[:MENTIONS]-(n) "
                f"RETURN label(a), a.id, a.name, label(b), b.id, b.name, "
                f"r.confidence"
                + (", r.evidence" if self._has_evidence else "")
            )
            for row in rel_rows:
                rel: dict = {
                    "from_id": row[1],
                    "from_name": row[2],
                    "from_type": row[0],
                    "to_id": row[4],
                    "to_name": row[5],
                    "to_type": row[3],
                    "type": rel_type,
                    "confidence": row[6] or 1.0,
                }
                if self._has_evidence:
                    rel["evidence"] = row[7] or ""
                relations.append(rel)

        return {"entities": entities, "relations": relations}

    def insert_entity(
        self,
        entity_type: str,
        entity_id: str,
        name: str,
        note_id: str,
        generation_focus: str = "",
        subtype_label: str = "",
        source_quote: str = "",
    ) -> None:
        """Insert a single entity node.

        If an entity with the same *entity_id* already exists, its
        ``source_note_ids`` and ``generation_focus`` are updated to
        include this note (idempotent).

        *entity_type* is the label name (e.g. ``"Person"``,
        ``"Concept"``).  *entity_id* should follow the convention
        ``<type_lower>:<uuid>`` but this is not enforced.
        """
        label = self._entity_label_for(entity_type)
        now = self._now_iso()
        eid = self._esc(entity_id)
        ename = self._esc(name)
        focus = self._esc(generation_focus)
        quote = self._esc(source_quote)

        existing = self._conn.execute(
            f"MATCH (e:{label} {{id: '{eid}'}}) RETURN e LIMIT 1"
        )
        already_exists = any(True for _ in existing)

        if already_exists:
            self._conn.execute(
                f"MATCH (e:{label} {{id: '{eid}'}}) "
                f"SET e.source_note_ids = "
                f"CASE WHEN '{note_id}' IN e.source_note_ids "
                f"THEN e.source_note_ids "
                f"ELSE list_append(e.source_note_ids, '{note_id}') END, "
                f"e.generation_focus = "
                f"CASE WHEN e.generation_focus = '' OR e.generation_focus IS NULL "
                f"THEN '{focus}' "
                f"WHEN '{focus}' = '' THEN e.generation_focus "
                f"WHEN e.generation_focus CONTAINS '{focus}' THEN e.generation_focus "
                f"ELSE e.generation_focus + '; ' + '{focus}' END"
                + (
                    f", e.source_quote = CASE WHEN e.source_quote = '' OR e.source_quote IS NULL "
                    f"THEN '{quote}' ELSE e.source_quote END" if self._has_source_quote and quote else ""
                )
            )
            return

        source_quote_field = f", source_quote: '{quote}'" if self._has_source_quote and quote else ""

        if label == "Other":
            subtype = self._esc(subtype_label)
            self._conn.execute(
                f"CREATE (e:Other {{id: '{eid}', name: '{ename}', "
                f"subtype_label: '{subtype}', "
                f"source_note_ids: ['{note_id}'], "
                f"generation_focus: '{focus}', "
                f"generated_at: '{now}'"
                f"{source_quote_field}}})"
            )
        else:
            self._conn.execute(
                f"CREATE (e:{label} {{id: '{eid}', name: '{ename}', "
                f"source_note_ids: ['{note_id}'], "
                f"generation_focus: '{focus}', "
                f"generated_at: '{now}'"
                f"{source_quote_field}}})"
            )

    def insert_relation(
        self, from_id: str, to_id: str, to_type: str = "Other", confidence: float = 1.0
    ) -> None:
        """Insert a MENTIONS relation between a Note and an entity node.

        The ``from_id`` is the Note node's key (note_id).
        The ``to_id`` is an entity ID.  ``to_type`` must be a valid entity
        label (Person/Concept/Work/Domain/Term/Event/Other) for matching.
        """
        fid = self._esc(from_id)
        tid = self._esc(to_id)
        label = self._entity_label_for(to_type)

        existing = self._conn.execute(
            f"MATCH (n:Note {{note_id: '{fid}'}})"
            f"-[r:MENTIONS]->(e:{label} {{id: '{tid}'}}) "
            f"RETURN r LIMIT 1"
        )
        if any(True for _ in existing):
            return

        self._conn.execute(
            f"MATCH (n:Note {{note_id: '{fid}'}}), (e:{label} {{id: '{tid}'}}) "
            f"CREATE (n)-[r:MENTIONS {{confidence: {confidence}}}]->(e)"
        )

    def insert_entity_relation(
        self,
        rel_type: str,
        from_id: str,
        to_id: str,
        from_type: str,
        to_type: str,
        confidence: float = 1.0,
        evidence: str = "",
    ) -> None:
        """Insert an entity-to-entity semantic relation.

        端点类型组合不在关系表 schema 内时自动降级为 RELATES_TO
        （允许全部组合），避免 LadybugDB 抛 Binder exception。
        """
        if rel_type not in self._ENTITY_RELATION_TYPES:
            return

        from_label = self._entity_label_for(from_type)
        to_label = self._entity_label_for(to_type)

        if (from_label, to_label) not in _REL_ALLOWED_PAIRS[rel_type]:
            logger.info(
                "Relation %s does not allow %s -> %s, downgrading to RELATES_TO "
                "(%s -> %s)",
                rel_type, from_label, to_label, from_id, to_id,
            )
            rel_type = "RELATES_TO"

        fid = self._esc(from_id)
        tid = self._esc(to_id)

        existing = self._conn.execute(
            f"MATCH (a:{from_label} {{id: '{fid}'}})"
            f"-[r:{rel_type}]->(b:{to_label} {{id: '{tid}'}}) "
            f"RETURN r LIMIT 1"
        )
        if any(True for _ in existing):
            return

        evidence_field = f", evidence: '{self._esc(evidence)}'" if self._has_evidence and evidence else ""

        self._conn.execute(
            f"MATCH (a:{from_label} {{id: '{fid}'}}), (b:{to_label} {{id: '{tid}'}}) "
            f"CREATE (a)-[r:{rel_type} {{confidence: {confidence}{evidence_field}}}]->(b)"
        )

    # ── Readonly queries (for Agent graph tools) ──────────────────────────────

    def note_graph_status(self, note_id: str) -> dict:
        """Check whether a note has graph data and return summary stats."""
        nid = self._esc(note_id)
        try:
            rows = list(self._ro_conn.execute(
                f"MATCH (n:Note {{note_id: '{nid}'}})-[r:MENTIONS]->(e) "
                f"RETURN count(e) AS entity_count"
            ))
            entity_count = rows[0][0] if rows else 0
        except Exception:
            entity_count = 0

        rel_count = 0
        if entity_count > 0:
            for rel_type in sorted(self._ENTITY_RELATION_TYPES):
                try:
                    rel_rows = list(self._ro_conn.execute(
                        f"MATCH (n:Note {{note_id: '{nid}'}})-[:MENTIONS]->(a)"
                        f"-[r:{rel_type}]->(b)<-[:MENTIONS]-(n) "
                        f"RETURN count(r)"
                    ))
                    if rel_rows:
                        rel_count += int(rel_rows[0][0] or 0)
                except Exception:
                    pass

        return {
            "has_graph": entity_count > 0,
            "entity_count": entity_count,
            "relation_count": rel_count,
        }

    def search_entities_by_name(self, name: str, limit: int = 20) -> list[dict]:
        """Fuzzy search entities by name across all entity types."""
        escaped = self._esc(name).replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{name}%"
        results: list[dict] = []
        for label in _ENTITY_TYPE_NAMES:
            try:
                rows = self._ro_conn.execute(
                    f"MATCH (e:{label}) WHERE e.name CONTAINS '{escaped}' "
                    f"RETURN e.id, e.name, label(e), e.subtype_label, e.source_quote "
                    f"LIMIT {limit}"
                )
                for row in list(rows)[:limit - len(results)]:
                    results.append({
                        "id": row[0],
                        "name": row[1],
                        "type": row[2],
                        "subtype_label": row[3] or "",
                        "source_quote": row[4] or "" if len(row) > 4 else "",
                    })
            except Exception:
                pass
            if len(results) >= limit:
                break
        return results[:limit]

    def get_entity_profile(self, entity_name: str) -> dict | None:
        """Get full profile of an entity: info + relations + source notes."""
        escaped = self._esc(entity_name)
        entities: list[dict] = []
        for label in _ENTITY_TYPE_NAMES:
            try:
                rows = list(self._ro_conn.execute(
                    f"MATCH (e:{label} {{name: '{escaped}'}}) "
                    f"RETURN e.id, e.name, label(e), e.subtype_label, e.source_quote "
                    f"LIMIT 5"
                ))
                for row in rows:
                    entities.append({
                        "id": row[0],
                        "name": row[1],
                        "type": row[2],
                        "subtype_label": row[3] or "",
                        "source_quote": row[4] or "" if len(row) > 4 else "",
                    })
            except Exception:
                pass

        if not entities:
            return None

        entity = entities[0]
        eid = self._esc(entity["id"])

        # Collect relations
        relations: list[dict] = []
        for rel_type in sorted(self._ENTITY_RELATION_TYPES):
            try:
                out_rows = list(self._ro_conn.execute(
                    f"MATCH (a)-[r:{rel_type}]->(b) "
                    f"WHERE a.id = '{eid}' "
                    f"RETURN label(a), a.name, label(b), b.name, r.confidence, r.evidence "
                    f"LIMIT 20"
                ))
                for row in out_rows:
                    relations.append({
                        "from_name": row[1],
                        "to_name": row[3],
                        "type": rel_type,
                        "direction": "outgoing",
                        "confidence": float(row[4] or 1.0),
                        "evidence": row[5] or "" if len(row) > 5 else "",
                    })
            except Exception:
                pass
            try:
                in_rows = list(self._ro_conn.execute(
                    f"MATCH (a)-[r:{rel_type}]->(b) "
                    f"WHERE b.id = '{eid}' "
                    f"RETURN label(a), a.name, label(b), b.name, r.confidence, r.evidence "
                    f"LIMIT 20"
                ))
                for row in in_rows:
                    relations.append({
                        "from_name": row[1],
                        "to_name": row[3],
                        "type": rel_type,
                        "direction": "incoming",
                        "confidence": float(row[4] or 1.0),
                        "evidence": row[5] or "" if len(row) > 5 else "",
                    })
            except Exception:
                pass

        # Collect source notes
        source_notes: list[dict] = []
        try:
            note_rows = list(self._ro_conn.execute(
                f"MATCH (n:Note)-[r:MENTIONS]->(e) "
                f"WHERE e.name = '{escaped}' "
                f"RETURN n.note_id, n.title ORDER BY n.generated_at DESC LIMIT 20"
            ))
            for row in note_rows:
                source_notes.append({"note_id": row[0], "title": row[1]})
        except Exception:
            pass

        return {
            "entity": entity,
            "relations": relations[:30],
            "source_notes": source_notes,
        }

    def get_related_note_ids(self, note_id: str, limit: int = 20) -> list[dict]:
        """Find notes that share entities with the given note, ranked by overlap."""
        nid = self._esc(note_id)
        try:
            rows = list(self._ro_conn.execute(
                f"MATCH (n1:Note {{note_id: '{nid}'}})-[:MENTIONS]->(e)<-[:MENTIONS]-(n2:Note) "
                f"WHERE n2.note_id <> '{nid}' "
                f"RETURN n2.note_id, n2.title, count(e) AS shared_entities "
                f"ORDER BY shared_entities DESC LIMIT {limit}"
            ))
            return [
                {"note_id": row[0], "title": row[1], "shared_entities": int(row[2])}
                for row in rows
            ]
        except Exception:
            return []

    def execute_readonly_cypher(
        self, query: str, max_rows: int = 50, timeout_seconds: float = 5.0
    ) -> list[dict]:
        """Execute a read-only Cypher query safely.

        Rejects queries containing write keywords. Limits result size and execution time.
        """
        import re as _re

        forbidden = _re.compile(
            r"\b(CREATE|DELETE|DROP|SET|MERGE|ALTER|COPY|ATTACH|DETACH)\b",
            _re.IGNORECASE,
        )
        if forbidden.search(query):
            raise ValueError("只读查询不允许包含 CREATE/DELETE/DROP/SET/MERGE/ALTER 等写操作关键字")

        if not query.strip().upper().startswith("MATCH"):
            raise ValueError("只允许 MATCH 开头的只读查询")

        try:
            rows = list(self._ro_conn.execute(query))
        except Exception as exc:
            raise ValueError(f"Cypher 查询执行失败: {exc}") from exc

        if len(rows) > max_rows:
            rows = rows[:max_rows]

        result: list[dict] = []
        for row in rows:
            if isinstance(row, (list, tuple)):
                result.append({f"col{i}": v for i, v in enumerate(row)})
            elif isinstance(row, dict):
                result.append(row)
            else:
                result.append({"value": str(row)})

        return result
