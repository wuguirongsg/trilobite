"""SQLite persistence for the OrganismCore exploration loop.

One process owns ``organism.db`` (WAL). The control thread is the only writer;
the API reads snapshots from cache. ``budget_ledger`` exists so a later
iteration can enforce budgets without a migration, but MVP never writes to it.
"""

from __future__ import annotations

import base64
import hashlib
import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from .models import (
    ORGANISM_SCHEMA_VERSION,
    ActionKind,
    Decision,
    Discovery,
    DiscoveryStatus,
    Episode,
    EpisodeStatus,
    Frontier,
    FrontierStatus,
    Measurement,
    MeasurementAvailability,
    Probe,
    ReadoutUpdate,
    TriggerOrigin,
)

ORGANISM_DB_NAME = "organism.db"
CHECKPOINT_DIR_NAME = "checkpoints"


class SchemaVersionMismatch(RuntimeError):
    """Raised when the on-disk schema is newer than this build understands."""


_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS frontiers (
    id              TEXT PRIMARY KEY,
    source_ref      TEXT NOT NULL DEFAULT '',
    content_version TEXT NOT NULL DEFAULT '',
    slot_epoch      INTEGER NOT NULL DEFAULT 0,
    status          TEXT NOT NULL DEFAULT 'active',
    stats           TEXT NOT NULL DEFAULT '{}',
    prediction_task TEXT NOT NULL DEFAULT '{}',
    created_at      REAL NOT NULL,
    updated_at      REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_frontiers_status ON frontiers(status, updated_at DESC);

CREATE TABLE IF NOT EXISTS episodes (
    id             TEXT PRIMARY KEY,
    frontier_id    TEXT NOT NULL DEFAULT '',
    action         TEXT NOT NULL,
    trigger_origin TEXT NOT NULL DEFAULT 'snn',
    decision_seq   INTEGER NOT NULL DEFAULT 0,
    policy_version TEXT NOT NULL DEFAULT '',
    status         TEXT NOT NULL DEFAULT 'pending',
    budget_reserved TEXT NOT NULL DEFAULT '{}',
    started_at     REAL,
    finished_at    REAL,
    created_at     REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_episodes_frontier ON episodes(frontier_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_episodes_status ON episodes(status, created_at DESC);

CREATE TABLE IF NOT EXISTS decisions (
    id               TEXT PRIMARY KEY,
    seq              INTEGER NOT NULL,
    input_snapshot   BLOB NOT NULL,
    neural_state_ref TEXT NOT NULL DEFAULT '',
    readout_r        BLOB NOT NULL,
    slot_mapping     TEXT NOT NULL DEFAULT '{}',
    mask             TEXT NOT NULL DEFAULT '[]',
    probabilities    TEXT NOT NULL DEFAULT '[]',
    sampled_action   INTEGER NOT NULL DEFAULT -1,
    rng_state        TEXT NOT NULL DEFAULT '',
    eligibility      BLOB NOT NULL,
    baseline         REAL NOT NULL DEFAULT 0,
    policy_version   TEXT NOT NULL DEFAULT '',
    created_at       REAL NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_decisions_seq ON decisions(seq);

CREATE TABLE IF NOT EXISTS probes (
    id                TEXT PRIMARY KEY,
    episode_id        TEXT NOT NULL,
    step              INTEGER NOT NULL,
    prediction_before TEXT NOT NULL DEFAULT '',
    observation_after TEXT NOT NULL DEFAULT '',
    evidence_hash     TEXT NOT NULL DEFAULT '',
    tool_receipt      TEXT NOT NULL DEFAULT '{}',
    created_at        REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_probes_episode ON probes(episode_id, step);

CREATE TABLE IF NOT EXISTS measurements (
    id                TEXT PRIMARY KEY,
    episode_id        TEXT NOT NULL,
    schema_version    INTEGER NOT NULL,
    lp                REAL NOT NULL DEFAULT 0,
    v                 REAL NOT NULL DEFAULT 0,
    n                 REAL NOT NULL DEFAULT 0,
    c                 REAL NOT NULL DEFAULT 0,
    d                 REAL NOT NULL DEFAULT 0,
    validation_set_id TEXT NOT NULL DEFAULT '',
    reward            REAL NOT NULL DEFAULT 0,
    prediction_loss   REAL NOT NULL DEFAULT 0,
    availability      TEXT NOT NULL DEFAULT 'insufficient_data',
    confidence        REAL NOT NULL DEFAULT 0,
    created_at        REAL NOT NULL,
    UNIQUE(episode_id, schema_version)
);

CREATE TABLE IF NOT EXISTS updates (
    id                   TEXT PRIMARY KEY,
    episode_id           TEXT NOT NULL UNIQUE,
    before_version       TEXT NOT NULL DEFAULT '',
    after_version        TEXT NOT NULL DEFAULT '',
    delta_norm           REAL NOT NULL DEFAULT 0,
    counterfactual_probs TEXT NOT NULL DEFAULT '[]',
    checkpoint_ref       TEXT NOT NULL DEFAULT '',
    created_at           REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS discoveries (
    id                   TEXT PRIMARY KEY,
    question             TEXT NOT NULL,
    status               TEXT NOT NULL DEFAULT 'pending',
    evidence_refs        TEXT NOT NULL DEFAULT '[]',
    counterevidence_refs TEXT NOT NULL DEFAULT '[]',
    theme                TEXT NOT NULL DEFAULT '',
    supersedes           TEXT,
    created_at           REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS budget_ledger (
    reservation_id TEXT PRIMARY KEY,
    period         TEXT NOT NULL,
    reserved       TEXT NOT NULL DEFAULT '{}',
    actual         TEXT NOT NULL DEFAULT '{}',
    status         TEXT NOT NULL DEFAULT 'reserved',
    created_at     REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS checkpoints (
    version    INTEGER PRIMARY KEY AUTOINCREMENT,
    file_path  TEXT NOT NULL,
    sha256     TEXT NOT NULL,
    size       INTEGER NOT NULL,
    active     INTEGER NOT NULL DEFAULT 0,
    healthy    INTEGER NOT NULL DEFAULT 1,
    created_at REAL NOT NULL
);
"""


class OrganismStore:
    """Single-process SQLite store for the exploration loop."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.checkpoint_dir = self.db_path.parent / CHECKPOINT_DIR_NAME
        self.checkpoint_dir.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(_SCHEMA)
            row = conn.execute(
                "SELECT value FROM meta WHERE key='schema_version'"
            ).fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO meta(key, value) VALUES('schema_version', ?)",
                    (str(ORGANISM_SCHEMA_VERSION),),
                )
                return
            stored = int(row["value"])
            if stored > ORGANISM_SCHEMA_VERSION:
                raise SchemaVersionMismatch(
                    f"organism.db schema {stored} is newer than supported "
                    f"{ORGANISM_SCHEMA_VERSION}"
                )
            if stored < ORGANISM_SCHEMA_VERSION:
                self._apply_migrations(conn, stored)
                conn.execute(
                    "UPDATE meta SET value=? WHERE key='schema_version'",
                    (str(ORGANISM_SCHEMA_VERSION),),
                )

    @staticmethod
    def _apply_migrations(conn: sqlite3.Connection, from_version: int) -> None:
        if from_version < 2:
            columns = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(discoveries)").fetchall()
            }
            if "theme" not in columns:
                conn.execute(
                    "ALTER TABLE discoveries ADD COLUMN theme TEXT NOT NULL DEFAULT ''"
                )
        if from_version < 3:
            columns = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(measurements)").fetchall()
            }
            if "prediction_loss" not in columns:
                conn.execute(
                    "ALTER TABLE measurements ADD COLUMN prediction_loss REAL NOT NULL DEFAULT 0"
                )

    @property
    def schema_version(self) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM meta WHERE key='schema_version'"
            ).fetchone()
        return int(row["value"]) if row else 0

    def set_meta(self, key: str, value: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO meta(key, value) VALUES(?, ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value
                """,
                (str(key), str(value)),
            )

    def get_meta(self, key: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM meta WHERE key=?", (str(key),)
            ).fetchone()
        return str(row["value"]) if row else None

    # --- frontiers -------------------------------------------------------

    def upsert_frontier(self, frontier: Frontier) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO frontiers (
                    id, source_ref, content_version, slot_epoch, status,
                    stats, prediction_task, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    source_ref=excluded.source_ref,
                    content_version=excluded.content_version,
                    slot_epoch=excluded.slot_epoch,
                    status=excluded.status,
                    stats=excluded.stats,
                    prediction_task=excluded.prediction_task,
                    updated_at=excluded.updated_at
                """,
                (
                    frontier.id,
                    frontier.source_ref,
                    frontier.content_version,
                    int(frontier.slot_epoch),
                    frontier.status.value,
                    _dump(frontier.stats),
                    _dump(frontier.prediction_task),
                    float(frontier.created_at),
                    float(frontier.updated_at),
                ),
            )

    def get_frontier(self, frontier_id: str) -> Frontier | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM frontiers WHERE id=?", (str(frontier_id),)
            ).fetchone()
        return _row_to_frontier(row) if row else None

    def list_frontiers(self, status: FrontierStatus | None = None) -> list[Frontier]:
        with self._connect() as conn:
            if status is None:
                rows = conn.execute(
                    "SELECT * FROM frontiers ORDER BY updated_at DESC, id DESC"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM frontiers WHERE status=? "
                    "ORDER BY updated_at DESC, id DESC",
                    (status.value,),
                ).fetchall()
        return [_row_to_frontier(row) for row in rows]

    # --- episodes --------------------------------------------------------

    def insert_episode(self, episode: Episode) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO episodes (
                    id, frontier_id, action, trigger_origin, decision_seq,
                    policy_version, status, budget_reserved, started_at,
                    finished_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    episode.id,
                    episode.frontier_id,
                    episode.action.value,
                    episode.trigger_origin.value,
                    int(episode.decision_seq),
                    episode.policy_version,
                    episode.status.value,
                    _dump(episode.budget_reserved),
                    episode.started_at,
                    episode.finished_at,
                    float(episode.created_at),
                ),
            )

    def get_episode(self, episode_id: str) -> Episode | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM episodes WHERE id=?", (str(episode_id),)
            ).fetchone()
        return _row_to_episode(row) if row else None

    def update_episode_status(
        self,
        episode_id: str,
        status: EpisodeStatus,
        *,
        finished_at: float | None = None,
        started_at: float | None = None,
    ) -> None:
        assignments = ["status=?"]
        params: list[Any] = [status.value]
        if started_at is not None:
            assignments.append("started_at=?")
            params.append(float(started_at))
        if finished_at is not None:
            assignments.append("finished_at=?")
            params.append(float(finished_at))
        params.append(str(episode_id))
        with self._connect() as conn:
            conn.execute(
                f"UPDATE episodes SET {', '.join(assignments)} WHERE id=?",
                params,
            )

    def list_episodes(
        self,
        *,
        status: EpisodeStatus | None = None,
        limit: int = 50,
    ) -> list[Episode]:
        bounded = max(1, int(limit))
        with self._connect() as conn:
            if status is None:
                rows = conn.execute(
                    "SELECT * FROM episodes ORDER BY created_at DESC, id DESC LIMIT ?",
                    (bounded,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM episodes WHERE status=? "
                    "ORDER BY created_at DESC, id DESC LIMIT ?",
                    (status.value, bounded),
                ).fetchall()
        return [_row_to_episode(row) for row in rows]

    def query_episodes(
        self,
        *,
        status: EpisodeStatus | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> tuple[list[Episode], str | None]:
        """Keyset-paginated episodes ordered newest first."""
        bounded = max(1, min(200, int(limit)))
        clauses: list[str] = []
        params: list[Any] = []
        if status is not None:
            clauses.append("status = ?")
            params.append(status.value)
        if cursor:
            at, last_id = _decode_cursor(cursor)
            clauses.append("(created_at < ? OR (created_at = ? AND id < ?))")
            params.extend([at, at, last_id])
        sql = "SELECT * FROM episodes"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY created_at DESC, id DESC LIMIT ?"
        params.append(bounded + 1)
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        has_more = len(rows) > bounded
        page = rows[:bounded]
        next_cursor = None
        if has_more and page:
            next_cursor = _encode_cursor(page[-1]["created_at"], page[-1]["id"])
        return [_row_to_episode(row) for row in page], next_cursor

    # --- decisions -------------------------------------------------------

    def insert_decision(self, decision: Decision) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO decisions (
                    id, seq, input_snapshot, neural_state_ref, readout_r,
                    slot_mapping, mask, probabilities, sampled_action,
                    rng_state, eligibility, baseline, policy_version, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    decision.id,
                    int(decision.seq),
                    sqlite3.Binary(decision.input_snapshot),
                    decision.neural_state_ref,
                    sqlite3.Binary(decision.readout_r),
                    _dump(decision.slot_mapping),
                    _dump(list(decision.mask)),
                    _dump(list(decision.probabilities)),
                    int(decision.sampled_action),
                    decision.rng_state,
                    sqlite3.Binary(decision.eligibility),
                    float(decision.baseline),
                    decision.policy_version,
                    float(decision.created_at),
                ),
            )

    def get_decision(self, decision_id: str) -> Decision | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM decisions WHERE id=?", (str(decision_id),)
            ).fetchone()
        return _row_to_decision(row) if row else None

    def get_decision_by_seq(self, seq: int) -> Decision | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM decisions WHERE seq=?", (int(seq),)
            ).fetchone()
        return _row_to_decision(row) if row else None

    # --- probes ----------------------------------------------------------

    def insert_probe(self, probe: Probe) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO probes (
                    id, episode_id, step, prediction_before, observation_after,
                    evidence_hash, tool_receipt, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    probe.id,
                    probe.episode_id,
                    int(probe.step),
                    probe.prediction_before,
                    probe.observation_after,
                    probe.evidence_hash,
                    _dump(probe.tool_receipt),
                    float(probe.created_at),
                ),
            )

    def has_probe(self, episode_id: str) -> bool:
        """True when a probe result was already persisted for this episode."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM probes WHERE episode_id=? LIMIT 1",
                (str(episode_id),),
            ).fetchone()
        return row is not None

    def list_probes(self, episode_id: str) -> list[Probe]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM probes WHERE episode_id=? ORDER BY step ASC, created_at ASC",
                (str(episode_id),),
            ).fetchall()
        return [_row_to_probe(row) for row in rows]

    # --- measurements ----------------------------------------------------

    def insert_measurement(self, measurement: Measurement) -> bool:
        """Insert once per ``(episode_id, schema_version)``; returns True if new."""
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO measurements (
                    id, episode_id, schema_version, lp, v, n, c, d,
                    validation_set_id, reward, prediction_loss, availability,
                    confidence, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    measurement.id,
                    measurement.episode_id,
                    int(measurement.schema_version),
                    float(measurement.lp),
                    float(measurement.v),
                    float(measurement.n),
                    float(measurement.c),
                    float(measurement.d),
                    measurement.validation_set_id,
                    float(measurement.reward),
                    float(measurement.prediction_loss),
                    measurement.availability.value,
                    float(measurement.confidence),
                    float(measurement.created_at),
                ),
            )
        return bool(cursor.rowcount)

    def get_measurement(self, episode_id: str) -> Measurement | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM measurements WHERE episode_id=? "
                "ORDER BY schema_version DESC LIMIT 1",
                (str(episode_id),),
            ).fetchone()
        return _row_to_measurement(row) if row else None

    # --- updates ---------------------------------------------------------

    def insert_update(self, update: ReadoutUpdate) -> bool:
        """Insert once per ``episode_id``; returns True if this call won."""
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO updates (
                    id, episode_id, before_version, after_version, delta_norm,
                    counterfactual_probs, checkpoint_ref, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    update.id,
                    update.episode_id,
                    update.before_version,
                    update.after_version,
                    float(update.delta_norm),
                    _dump(list(update.counterfactual_probs)),
                    update.checkpoint_ref,
                    float(update.created_at),
                ),
            )
        return bool(cursor.rowcount)

    def get_update(self, episode_id: str) -> ReadoutUpdate | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM updates WHERE episode_id=?", (str(episode_id),)
            ).fetchone()
        return _row_to_update(row) if row else None

    # --- discoveries -----------------------------------------------------

    def insert_discovery(self, discovery: Discovery) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO discoveries (
                    id, question, status, evidence_refs, counterevidence_refs,
                    theme, supersedes, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    discovery.id,
                    discovery.question,
                    discovery.status.value,
                    _dump(list(discovery.evidence_refs)),
                    _dump(list(discovery.counterevidence_refs)),
                    discovery.theme,
                    discovery.supersedes,
                    float(discovery.created_at),
                ),
            )

    def list_discoveries(
        self,
        *,
        status: DiscoveryStatus | None = None,
        limit: int = 100,
    ) -> list[Discovery]:
        bounded = max(1, int(limit))
        with self._connect() as conn:
            if status is None:
                rows = conn.execute(
                    "SELECT * FROM discoveries ORDER BY created_at DESC LIMIT ?",
                    (bounded,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM discoveries WHERE status=? "
                    "ORDER BY created_at DESC LIMIT ?",
                    (status.value, bounded),
                ).fetchall()
        return [_row_to_discovery(row) for row in rows]

    # --- checkpoints -----------------------------------------------------

    def save_checkpoint(
        self,
        payload: bytes,
        *,
        created_at: float | None = None,
    ) -> dict[str, Any]:
        """Write an immutable file, then atomically flip the active pointer."""
        data = bytes(payload)
        digest = hashlib.sha256(data).hexdigest()
        target = self.checkpoint_dir / f"ckpt-{time.time_ns()}-{digest[:12]}.bin"
        temporary = target.with_suffix(".tmp")
        temporary.write_bytes(data)
        temporary.replace(target)
        with self._connect() as conn:
            conn.execute("UPDATE checkpoints SET active=0 WHERE active=1")
            cursor = conn.execute(
                """
                INSERT INTO checkpoints (file_path, sha256, size, active, healthy, created_at)
                VALUES (?, ?, ?, 1, 1, ?)
                """,
                (str(target), digest, len(data), float(created_at or time.time())),
            )
            version = int(cursor.lastrowid)
        return {
            "version": version,
            "file_path": str(target),
            "sha256": digest,
            "size": len(data),
        }

    def get_active_checkpoint_meta(self) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM checkpoints WHERE active=1 ORDER BY version DESC LIMIT 1"
            ).fetchone()
        if row is None:
            return None
        return {
            "version": int(row["version"]),
            "file_path": row["file_path"],
            "sha256": row["sha256"],
            "size": int(row["size"]),
            "healthy": bool(row["healthy"]),
        }

    def load_active_checkpoint(self) -> dict[str, Any] | None:
        """Return the newest healthy checkpoint, falling back on corruption.

        A missing or hash-mismatched file is marked unhealthy and skipped; the
        most recent still-valid checkpoint is promoted to active.
        """
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM checkpoints ORDER BY version DESC"
            ).fetchall()
            for row in rows:
                version = int(row["version"])
                path = Path(row["file_path"])
                digest = row["sha256"]
                if not path.is_file():
                    self._mark_unhealthy(conn, version)
                    continue
                data = path.read_bytes()
                if hashlib.sha256(data).hexdigest() != digest:
                    self._mark_unhealthy(conn, version)
                    continue
                if not row["active"]:
                    conn.execute("UPDATE checkpoints SET active=0 WHERE active=1")
                    conn.execute(
                        "UPDATE checkpoints SET active=1 WHERE version=?", (version,)
                    )
                return {
                    "version": version,
                    "sha256": digest,
                    "payload": data,
                }
        return None

    @staticmethod
    def _mark_unhealthy(conn: sqlite3.Connection, version: int) -> None:
        conn.execute(
            "UPDATE checkpoints SET healthy=0, active=0 WHERE version=?", (version,)
        )

    # --- reserved budget ledger -----------------------------------------

    def budget_ledger_count(self) -> int:
        with self._connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM budget_ledger").fetchone()[0])


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _encode_cursor(created_at: float, episode_id: str) -> str:
    raw = json.dumps(
        {"t": float(created_at), "i": str(episode_id)}, separators=(",", ":")
    )
    return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii")


def _decode_cursor(cursor: str) -> tuple[float, str]:
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8")
        data = json.loads(raw)
        return float(data["t"]), str(data["i"])
    except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError("invalid cursor") from exc


def _load(raw: Any, fallback: Any) -> Any:
    if raw is None:
        return fallback
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return fallback


def _row_to_frontier(row: sqlite3.Row) -> Frontier:
    return Frontier(
        id=row["id"],
        source_ref=row["source_ref"],
        content_version=row["content_version"],
        slot_epoch=int(row["slot_epoch"]),
        status=FrontierStatus(row["status"]),
        stats=_load(row["stats"], {}),
        prediction_task=_load(row["prediction_task"], {}),
        created_at=float(row["created_at"]),
        updated_at=float(row["updated_at"]),
    )


def _row_to_episode(row: sqlite3.Row) -> Episode:
    return Episode(
        id=row["id"],
        frontier_id=row["frontier_id"],
        action=ActionKind(row["action"]),
        trigger_origin=TriggerOrigin(row["trigger_origin"]),
        decision_seq=int(row["decision_seq"]),
        policy_version=row["policy_version"],
        status=EpisodeStatus(row["status"]),
        budget_reserved=_load(row["budget_reserved"], {}),
        started_at=float(row["started_at"]) if row["started_at"] is not None else None,
        finished_at=float(row["finished_at"]) if row["finished_at"] is not None else None,
        created_at=float(row["created_at"]),
    )


def _row_to_decision(row: sqlite3.Row) -> Decision:
    return Decision(
        id=row["id"],
        seq=int(row["seq"]),
        input_snapshot=bytes(row["input_snapshot"]),
        neural_state_ref=row["neural_state_ref"],
        readout_r=bytes(row["readout_r"]),
        slot_mapping=_load(row["slot_mapping"], {}),
        mask=tuple(bool(value) for value in _load(row["mask"], [])),
        probabilities=tuple(float(value) for value in _load(row["probabilities"], [])),
        sampled_action=int(row["sampled_action"]),
        rng_state=row["rng_state"],
        eligibility=bytes(row["eligibility"]),
        baseline=float(row["baseline"]),
        policy_version=row["policy_version"],
        created_at=float(row["created_at"]),
    )


def _row_to_probe(row: sqlite3.Row) -> Probe:
    return Probe(
        id=row["id"],
        episode_id=row["episode_id"],
        step=int(row["step"]),
        prediction_before=row["prediction_before"],
        observation_after=row["observation_after"],
        evidence_hash=row["evidence_hash"],
        tool_receipt=_load(row["tool_receipt"], {}),
        created_at=float(row["created_at"]),
    )


def _row_to_measurement(row: sqlite3.Row) -> Measurement:
    return Measurement(
        id=row["id"],
        episode_id=row["episode_id"],
        schema_version=int(row["schema_version"]),
        lp=float(row["lp"]),
        v=float(row["v"]),
        n=float(row["n"]),
        c=float(row["c"]),
        d=float(row["d"]),
        validation_set_id=row["validation_set_id"],
        reward=float(row["reward"]),
        prediction_loss=(
            float(row["prediction_loss"])
            if "prediction_loss" in row.keys()
            else 0.0
        ),
        availability=MeasurementAvailability(row["availability"]),
        confidence=float(row["confidence"]),
        created_at=float(row["created_at"]),
    )


def _row_to_update(row: sqlite3.Row) -> ReadoutUpdate:
    return ReadoutUpdate(
        id=row["id"],
        episode_id=row["episode_id"],
        before_version=row["before_version"],
        after_version=row["after_version"],
        delta_norm=float(row["delta_norm"]),
        counterfactual_probs=tuple(
            float(value) for value in _load(row["counterfactual_probs"], [])
        ),
        checkpoint_ref=row["checkpoint_ref"],
        created_at=float(row["created_at"]),
    )


def _row_to_discovery(row: sqlite3.Row) -> Discovery:
    return Discovery(
        id=row["id"],
        question=row["question"],
        status=DiscoveryStatus(row["status"]),
        evidence_refs=tuple(str(value) for value in _load(row["evidence_refs"], [])),
        counterevidence_refs=tuple(
            str(value) for value in _load(row["counterevidence_refs"], [])
        ),
        theme=row["theme"] if "theme" in row.keys() else "",
        supersedes=row["supersedes"],
        created_at=float(row["created_at"]),
    )


__all__ = [
    "ORGANISM_DB_NAME",
    "CHECKPOINT_DIR_NAME",
    "OrganismStore",
    "SchemaVersionMismatch",
]
