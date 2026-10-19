"""Local supervised continual learning. The supervisor and gates are not evolved.

Reviewed demonstrations are provisional evidence, not user satisfaction guarantees.
LLM review lives in snn_teacher; this module only persists and trains locally.
"""
from __future__ import annotations

import hashlib
import copy
import json
import logging
import os
import re
from pathlib import Path
import sqlite3
import subprocess
import threading
import time
import uuid
from contextlib import contextmanager

from tlb_agent.core.snn_prefetch import Candidates, MAX_OUTPUT, RuntimeConfig, VERSION, lexical, runtime_config, task_key
from tlb_agent.core.snn_feedback_store import FeedbackStoreMixin

logger = logging.getLogger(__name__)


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _write(path: Path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as file:
        file.write(_json(value))
        file.flush()
        os.fsync(file.fileno())
    temporary.replace(path)


class TeacherTrace:
    """Only independently executed LLM choices are labelled, never SNN choices."""

    def __init__(self, task: str, root: Path, available: set[str]):
        self.task = task[:500]
        self.state = Candidates(task, root, available)
        self.steps = []
        self.actions = []
        self.valid = True
        self.reason = ""
        self.rejected_tool = ""

    def reject(self, reason: str, tool: str = ""):
        if self.valid:
            self.reason = reason
            self.rejected_tool = tool
        self.valid = False

    def _path(self, value):
        if not isinstance(value, str):
            return None
        try:
            relative = (self.state.root / value).resolve().relative_to(self.state.root).as_posix()
            return "" if relative == "." else relative
        except (ValueError, OSError):
            return None

    def observe(self, name: str, args: dict, output: str, ok: bool):
        if not self.valid:
            return
        if not ok:
            self.reject("tool_failed", name)
            return
        selected = None
        for identity, action in self.state.actions.items():
            if identity in self.state.used or action["name"] != name:
                continue
            expected = action["args"]
            if name == "list_dir":
                match = self._path(args.get("path", "")) == expected["path"]
            elif name == "read_file":
                meta = re.match(r"path_meta: unit=line .*?total_lines=(\d+) ", str(output).split("\n", 1)[0])
                limit = args.get("limit", 200)
                same_window = limit == expected["limit"] or (
                    limit > expected["limit"] and meta is not None
                    and int(meta[1]) - expected["offset"] + 1 <= expected["limit"])
                match = (self._path(args.get("path")) == expected["path"]
                         and max(1, args.get("offset", 1)) == expected["offset"] and same_window
                         and not args.get("outline_only") and args.get("unit", "line") == "line"
                         and not args.get("char_offset") and args.get("encoding", "auto") == "auto")
            else:
                query = args.get("query", "")
                match = (query == expected.get("query") and args.get("regex") is True)
                if not args.get("regex") and query.isidentifier():
                    match = expected.get("query") == rf"\b{query}\b"
                match = (match and self._path(args.get("folder", "")) == "" and not args.get("glob")
                         and not args.get("case_sensitive") and args.get("encoding", "auto") == "auto"
                         and args.get("limit", 50) >= expected["limit"])
            if match:
                selected = identity
                break
        # Do not silently delete unsupported/error actions then claim ready.
        if selected is None or len(self.steps) >= 5:
            self.reject("candidate_unavailable" if selected is None else "step_budget", name)
            return
        self.steps.append([self.state.observe(6 - len(self.steps)), selected])
        self.actions.append({"name": name, "args": self.state.actions[selected]["args"]})
        observed = "\n".join(str(output).splitlines()[:12]) if name == "search_files" else str(output)
        self.state.result(selected, observed[:MAX_OUTPUT])

    def demonstration(self):
        if not self.valid or not self.steps:
            return None
        return {"steps": [*self.steps, [self.state.observe(6 - len(self.steps)), "ready"]]}


class LearningStore(FeedbackStoreMixin):
    def __init__(self, root: Path, config: RuntimeConfig):
        if not root.is_absolute():
            raise ValueError("SNN data directory must be absolute")
        self.root = root / "snn-learning"
        self.root.mkdir(parents=True, exist_ok=True)
        self.config = config
        self.db = self.root / "learning.db"
        self.lock = threading.Lock()
        self.thread = None
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS samples (
                    id TEXT PRIMARY KEY, fingerprint TEXT UNIQUE, created REAL, task TEXT,
                    actions TEXT, demo TEXT, status TEXT NOT NULL DEFAULT 'queued', run_id TEXT);
                CREATE TABLE IF NOT EXISTS trainings (
                    id TEXT PRIMARY KEY, sample_id TEXT, created REAL, finished REAL,
                    status TEXT, reason TEXT, parent TEXT, model TEXT, metrics TEXT);
                CREATE TABLE IF NOT EXISTS collections (
                    run_id TEXT PRIMARY KEY, created REAL NOT NULL, updated REAL NOT NULL,
                    status TEXT NOT NULL, reason TEXT NOT NULL, tool TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS reviews (
                    run_id TEXT PRIMARY KEY, created REAL, finished REAL, status TEXT,
                    reason TEXT, assessment TEXT);
                CREATE TABLE IF NOT EXISTS evidence_reviews (
                    run_id TEXT PRIMARY KEY, created REAL, status TEXT, total INTEGER,
                    kept INTEGER, decisions TEXT);
                CREATE TABLE IF NOT EXISTS feedback (
                    run_id TEXT PRIMARY KEY, created REAL, finished REAL, status TEXT,
                    parent TEXT, scope TEXT, task TEXT, steps TEXT, decisions TEXT, training_id TEXT);
                CREATE TABLE IF NOT EXISTS feedback_holds (
                    scope TEXT, task TEXT, run_id TEXT, PRIMARY KEY(scope,task));
                CREATE TABLE IF NOT EXISTS feedback_superseded (
                    sample_id TEXT PRIMARY KEY, run_id TEXT);
            """)
            if "review" not in {row[1] for row in db.execute("PRAGMA table_info(samples)")}:
                db.execute("ALTER TABLE samples ADD COLUMN review TEXT")
            if self._get(db, "active") is None:
                seed = Path(config.checkpoint)
                model = json.loads(seed.read_text())
                manifest = json.loads(seed.with_suffix(".prefetch.json").read_text())
                if manifest.get("adapter") != VERSION or manifest.get("sha256") != hashlib.sha256(seed.read_bytes()).hexdigest():
                    raise ValueError("initial checkpoint manifest mismatch")
                target = self.root / "seed.json"
                _write(target, model)
                self._manifest(target)
                self._set(db, "active", str(target))
                self._set(db, "seed", str(target))
                self._set(db, "seed_examples", manifest.get("unique_trajectories", 0))
                self._set(db, "enabled", True)
                self._set(db, "anchors", model.get("replay", []))
            # Crash recovery: the only active pointer change shares the completion transaction.
            db.execute("UPDATE samples SET status='queued' WHERE status='training'")
            db.execute("UPDATE samples SET status='review_required' WHERE review IS NULL AND status IN ('queued','error')")
            db.execute("UPDATE trainings SET status='interrupted',reason='process_restarted',finished=? WHERE status='training'", (time.time(),))
            db.execute("UPDATE feedback SET status='queued' WHERE status='training'")
            db.execute("UPDATE feedback SET status='interrupted',finished=? WHERE status='reviewing'", (time.time(),))
            db.execute("UPDATE collections SET status='skipped',reason='task_interrupted',updated=? WHERE status='observing'", (time.time(),))
            db.execute("UPDATE reviews SET status='interrupted',reason='review_interrupted',finished=? WHERE status='reviewing'", (time.time(),))
            db.execute("UPDATE collections SET status='skipped',reason='review_interrupted',updated=? WHERE status='reviewing'", (time.time(),))

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.db, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def _get(db, key, default=None):
        row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    @staticmethod
    def _set(db, key, value):
        db.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, _json(value)))

    @staticmethod
    def _manifest(model):
        _write(model.with_suffix(".prefetch.json"), {
            "adapter": VERSION, "sha256": hashlib.sha256(model.read_bytes()).hexdigest(),
        })

    def active(self):
        with self.connect() as db:
            return RuntimeConfig(self.config.worker, self._get(db, "active"))

    def binaries_ready(self):
        return all(p.is_file() and os.access(p, os.X_OK) for p in (self._binary("train"), self._binary("evaluate")))

    def is_snn_enabled(self):
        with self.connect() as db:
            return bool(self._get(db, "snn_enabled", True))

    def snn_token(self):
        with self.connect() as db:
            return self._get(db, "snn_revision", 0) if self._get(db, "snn_enabled", True) else None

    def _learning_on(self, db):
        return self._get(db, "snn_enabled", True) and self._get(db, "enabled", True)

    def set_snn_enabled(self, enabled: bool):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._set(db, "snn_enabled", enabled)
            self._set(db, "snn_revision", self._get(db, "snn_revision", 0) + 1)
            self._set(db, "revision", self._get(db, "revision", 0) + 1)
            if enabled and self._get(db, "enabled", True):
                db.execute("UPDATE samples SET status='queued' WHERE status='error' AND review IS NOT NULL")
        if enabled:
            self.kick()

    def record_evidence_review(self, run_id, status, total, kept, decisions):
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO evidence_reviews VALUES(?,?,?,?,?,?)",
                       (run_id, time.time(), status, total, kept, _json(decisions)))

    def _binary(self, name):
        worker = Path(self.config.worker)
        return worker.with_name(name + (".exe" if worker.suffix.lower() == ".exe" else ""))

    def enqueue(self, trace: TeacherTrace, run_id: str):
        demo = trace.demonstration()
        if demo is None:
            self.record_collection(run_id, "skipped", trace.reason or ("invalid_trace" if not trace.valid else "no_tool_demonstration"), trace.rejected_tool)
            return False
        encoded = _json(demo)
        review = getattr(trace, "review", None)
        if (not isinstance(review, dict) or review.get("approve") is not True
                or review.get("version") != "snn-teacher-review-v1"
                or review.get("demo_sha256") != hashlib.sha256(encoded.encode()).hexdigest()):
            self.record_collection(run_id, "skipped", "review_required")
            return False
        if len(encoded.encode()) > 256_000:
            self.record_collection(run_id, "skipped", "payload_too_large")
            return False
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if not self._get(db, "snn_enabled", True):
                self._collection(db, run_id, "skipped", "snn_disabled")
                return False
            if not self._get(db, "enabled", True):
                self._collection(db, run_id, "skipped", "learning_paused")
                return False
            if hasattr(trace, "revision") and trace.revision != self._get(db, "revision", 0):
                self._collection(db, run_id, "skipped", "learning_changed")
                return False
            if db.execute("SELECT COUNT(*) FROM samples WHERE status='queued'").fetchone()[0] >= 100:
                self._collection(db, run_id, "skipped", "queue_full")
                return False
            hold = db.execute("SELECT run_id FROM feedback_holds WHERE scope=? AND task=?",
                              (review.get("scope"), task_key(trace.task))).fetchone()
            content = {"scope": review.get("scope"), "demo": demo}
            if hold:
                content["corrected_after"] = hold["run_id"]
            fingerprint = hashlib.sha256(_json(content).encode()).hexdigest()
            inserted = db.execute("INSERT OR IGNORE INTO samples(id,fingerprint,created,task,actions,demo,run_id,review) VALUES(?,?,?,?,?,?,?,?)",
                       (uuid.uuid4().hex, fingerprint, time.time(),
                        trace.task, _json(trace.actions), encoded, run_id, _json(review))).rowcount
            self._collection(db, run_id, "queued" if inserted else "skipped", "enqueued" if inserted else "duplicate")
        self.kick()
        return bool(inserted)

    def begin_review(self, run_id):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if not self._get(db, "snn_enabled", True):
                self._collection(db, run_id, "skipped", "snn_disabled")
                return None
            if not self._get(db, "enabled", True):
                self._collection(db, run_id, "skipped", "learning_paused")
                return None
            if db.execute("SELECT COUNT(*) FROM samples WHERE status='queued'").fetchone()[0] >= 100:
                self._collection(db, run_id, "skipped", "queue_full")
                return None
            if db.execute("SELECT 1 FROM reviews WHERE run_id=?", (run_id,)).fetchone():
                return None
            db.execute("INSERT INTO reviews VALUES(?,?,NULL,'reviewing','',NULL)", (run_id, time.time()))
            self._collection(db, run_id, "reviewing", "reviewing")
            return self._get(db, "revision", 0)

    def fail_review(self, run_id, reason):
        with self.connect() as db:
            changed = db.execute("UPDATE reviews SET status='error',reason=?,finished=? WHERE run_id=? AND status='reviewing'", (reason, time.time(), run_id)).rowcount
            if changed:
                self._collection(db, run_id, "skipped", reason)

    def finish_review(self, run_id, revision, trace, decision):
        # Persist the audit first; insertion rechecks the same revision ticket
        # so pause/rollback cannot revive a review that was already in flight.
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT status FROM reviews WHERE run_id=?", (run_id,)).fetchone()
            if row is None or row["status"] != "reviewing":
                return
            if not self._learning_on(db) or revision != self._get(db, "revision", 0):
                db.execute("UPDATE reviews SET status='interrupted',reason='learning_changed',finished=? WHERE run_id=?", (time.time(), run_id))
                self._collection(db, run_id, "skipped", "learning_changed")
                return
            status = "approved" if trace is not None else "rejected"
            db.execute("UPDATE reviews SET status=?,reason=?,assessment=?,finished=? WHERE run_id=?",
                       (status, decision["reason"], _json(decision), time.time(), run_id))
            if trace is None:
                self._collection(db, run_id, "skipped", "review_rejected")
                return
            # enqueue is called after commit, with the revision checked again.
        # enqueue's own transaction checks this ticket while inserting.
        trace.revision = revision
        self.enqueue(trace, run_id)

    @staticmethod
    def _collection(db, run_id, status, reason, tool=""):
        now = time.time()
        db.execute("""INSERT INTO collections VALUES(?,?,?,?,?,?)
                      ON CONFLICT(run_id) DO UPDATE SET updated=excluded.updated,status=excluded.status,
                      reason=excluded.reason,tool=excluded.tool""", (run_id, now, now, status, reason, tool[:80]))

    def record_collection(self, run_id, status, reason, tool=""):
        with self.connect() as db:
            self._collection(db, run_id, status, reason, tool)

    def kick(self):
        with self.lock:
            if self.thread and self.thread.is_alive():
                return
            if not self.binaries_ready() or not self.is_snn_enabled():
                return
            self.thread = threading.Thread(target=self._drain, daemon=True, name="snn-learning")
            self.thread.start()

    def _command(self, name, *paths):
        if not self.is_snn_enabled():
            raise RuntimeError("snn_disabled")
        binary = self._binary(name)
        result = subprocess.run([str(binary), *map(str, paths)], capture_output=True, timeout=120,
                                creationflags=0x08000000 if os.name == "nt" else 0)
        if result.returncode:
            # Do not expose process output / encoded document contents in the UI.
            raise RuntimeError(f"{name}_failed_exit_{result.returncode}")
        return json.loads(result.stdout) if name in {"evaluate", "reinforce"} else None

    def _evaluate(self, model, demos, folder, label):
        path = folder / f"{label}.json"
        _write(path, demos)
        result = self._command("evaluate", model, path)["correct"]
        expected = sum(len(d["steps"]) for d in demos)
        if len(result) != expected or not all(type(x) is bool for x in result):
            raise ValueError("invalid_evaluator_result")
        return result

    def _lineage(self, db):
        active = self._get(db, "active")
        lineage = set()
        while active:
            row = db.execute("SELECT sample_id,parent FROM trainings WHERE model=? AND status='promoted'", (active,)).fetchone()
            if not row:
                break
            if row["sample_id"] is not None:
                lineage.add(row["sample_id"])
            active = row["parent"]
        superseded = {row[0] for row in db.execute("SELECT sample_id FROM feedback_superseded")}
        return lineage - superseded

    def _active_training_ids(self, db):
        active, identities = self._get(db, "active"), set()
        while active:
            row = db.execute("SELECT id,parent FROM trainings WHERE model=? AND status='promoted'", (active,)).fetchone()
            if row is None:
                break
            identities.add(row["id"])
            active = row["parent"]
        return identities

    @staticmethod
    def _candidate_replay(demos, library):
        """Additional distractor probe; the stored replay baseline is untouched."""
        probes = copy.deepcopy(demos)
        options = []
        for item in library:
            action = item["action"]
            identity = hashlib.sha256(_json([action["name"], action["args"]]).encode()).hexdigest()[:24]
            options.append({"id": identity, "tool": action["name"],
                            "argument": json.dumps(action["args"], ensure_ascii=False),
                            "description": lexical(json.dumps(action["args"], ensure_ascii=False))})
        for demo in probes:
            used = set()
            for observation, expected in demo["steps"]:
                current = {item["id"] for item in observation["candidates"]}
                observation["candidates"].extend(item for item in options if item["id"] not in current | used)
                used.add(expected)
        return probes

    def _drain(self):
        try:
            while self._feedback_one() or self._train_one():
                pass
        except Exception:
            logger.exception("SNN learning queue failed")
        finally:
            # Coordinate with enqueue to avoid losing a sample at worker exit.
            with self.lock:
                self.thread = None
                with self.connect() as db:
                    pending = self._learning_on(db) and (db.execute("SELECT 1 FROM samples WHERE status='queued'").fetchone() or self._feedback_pending(db))
                if pending:
                    self.thread = threading.Thread(target=self._drain, daemon=True, name="snn-learning")
                    self.thread.start()

    def _train_one(self):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if not self._learning_on(db):
                return False
            sample = db.execute("SELECT * FROM samples WHERE status='queued' AND review IS NOT NULL ORDER BY created LIMIT 1").fetchone()
            if not sample:
                return False
            parent = self._get(db, "active")
            revision = self._get(db, "revision", 0)
            identity = uuid.uuid4().hex
            db.execute("UPDATE samples SET status='training' WHERE id=?", (sample["id"],))
            db.execute("INSERT INTO trainings(id,sample_id,created,status,parent) VALUES(?,?,?,'training',?)",
                       (identity, sample["id"], time.time(), parent))
            anchors = self._get(db, "anchors", [])
            lineage = self._lineage(db)
            for row in db.execute("SELECT id,demo FROM samples ORDER BY created DESC"):
                if row["id"] in lineage:
                    anchors.append(json.loads(row["demo"]))
                    if len(anchors) >= 94:
                        break
        folder = self.root / identity
        model = folder / "policy.json"
        metrics = {}
        status, reason = "error", "training_failed"
        try:
            folder.mkdir()
            demo = json.loads(sample["demo"])
            base = json.loads(Path(parent).read_text())
            review = json.loads(sample["review"])
            additions = [{"scope": review["scope"], "action": action} for action in json.loads(sample["actions"])] if review.get("scope") else []
            library = base.get("candidate_actions", [])
            library = library + [a for a in additions if a not in library]
            if len(library) > 256:
                raise ValueError("candidate_library_full")
            applicable = [a for a in library if a["scope"] == review.get("scope")]
            # A queued sample may have been collected against an older parent.
            # Include the current candidates before learning/evaluating it.
            demo = self._candidate_replay([demo], applicable)[0]
            if any(len(obs["candidates"]) > 34 for obs, _ in demo["steps"]):
                raise ValueError("candidate_unavailable")
            before_new = self._evaluate(parent, [demo], folder, "before-new")
            new_candidates = any(a not in base.get("candidate_actions", []) for a in additions)
            permit = {"scope": review.get("scope"), "task": task_key(sample["task"]),
                      "actions": json.loads(sample["actions"]), "review_version": review.get("version")}
            permits = base.get("execution_prefixes", [])
            with self.connect() as db:
                held = db.execute("SELECT 1 FROM feedback_holds WHERE scope=? AND task=?", (review.get("scope"), task_key(sample["task"]))).fetchone()
            new_permit = bool(review.get("scope")) and (permit not in permits or bool(held))
            if new_permit and len(permits) >= 256:
                raise ValueError("execution_scope_full")
            if all(before_new) and not new_candidates and not new_permit:
                status, reason = "already_known", "already_matches_demonstration"
            else:
                before_old = self._evaluate(parent, anchors, folder, "before-old")
                probes = self._candidate_replay(anchors, applicable)
                before_options = self._evaluate(parent, probes, folder, "before-options") if additions else []
                training = folder / "demonstrations.json"
                _write(training, [demo] * 8)
                self._command("train", parent, training, model)
                candidate = json.loads(model.read_text())
                base = json.loads(Path(parent).read_text())
                if candidate.get("parent") != base["generation"] or candidate.get("generation") != base["generation"] + 1:
                    raise ValueError("invalid_lineage")
                # Carry local action metadata through Rust's checkpoint writer.
                candidate["candidate_actions"] = library
                candidate["execution_prefixes"] = ([permit] + [p for p in permits if (p.get("scope"), p.get("task")) != (permit["scope"], permit["task"])]) if review.get("scope") else permits
                _write(model, candidate)
                after_new = self._evaluate(model, [demo], folder, "after-new")
                after_old = self._evaluate(model, anchors, folder, "after-old")
                after_options = self._evaluate(model, probes, folder, "after-options") if additions else []
                retained = all(not previous or current for previous, current in zip(before_old, after_old))
                options_retained = all(not previous or current for previous, current in zip(before_options, after_options))
                metrics = {"new_before": sum(before_new), "new_after": sum(after_new), "new_total": len(after_new),
                           "old_before": sum(before_old), "old_after": sum(after_old), "old_total": len(after_old)}
                if additions:
                    metrics.update(options_before=sum(before_options), options_after=sum(after_options), options_total=len(after_options))
                if all(after_new) and retained and options_retained:
                    self._manifest(model)
                    status, reason = "promoted", "new_trace_learned_old_replay_retained"
                else:
                    status, reason = "rejected", "old_candidate_regression" if not options_retained else "old_replay_regression" if not retained else "new_trace_not_learned"
            with self.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                # Pause and rollback invalidate a training attempt already in flight.
                if status == "promoted" and (not self._learning_on(db) or self._get(db, "active") != parent
                                             or self._get(db, "revision", 0) != revision):
                    status, reason = "rejected", "active_model_or_learning_changed"
                if status == "promoted":
                    self._set(db, "active", str(model))
                    db.execute("DELETE FROM feedback_holds WHERE scope=? AND task=?", (review.get("scope"), task_key(sample["task"])))
                db.execute("UPDATE samples SET status=? WHERE id=?", (status, sample["id"]))
                db.execute("UPDATE trainings SET status=?,reason=?,finished=?,model=?,metrics=? WHERE id=?",
                           (status, reason, time.time(), str(model) if model.exists() else None, _json(metrics), identity))
        except Exception as exc:
            with self.connect() as db:
                db.execute("UPDATE samples SET status='error' WHERE id=?", (sample["id"],))
                db.execute("UPDATE trainings SET status='error',reason=?,finished=?,metrics=? WHERE id=?",
                           (str(exc)[:120] if isinstance(exc, (RuntimeError, ValueError)) else type(exc).__name__,
                            time.time(), _json(metrics), identity))
        return True

    def set_enabled(self, enabled: bool):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._set(db, "enabled", enabled)
            self._set(db, "revision", self._get(db, "revision", 0) + 1)
            if enabled:
                db.execute("UPDATE samples SET status='queued' WHERE status='error' AND review IS NOT NULL")
        if enabled:
            self.kick()

    def rollback(self):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            active = self._get(db, "active")
            row = db.execute("SELECT parent FROM trainings WHERE model=? AND status='promoted'", (active,)).fetchone()
            if row is None:
                raise ValueError("no_previous_model")
            self._set(db, "active", row["parent"])
            self._set(db, "enabled", False)
            self._set(db, "revision", self._get(db, "revision", 0) + 1)
            self._set(db, "last_rollback", time.time())

    def status(self):
        with self.connect() as db:
            active = self._get(db, "active")
            model = json.loads(Path(active).read_text())
            lineage = self._lineage(db)
            samples = []
            active_trainings = self._active_training_ids(db)
            for row in db.execute("SELECT id,created,task,actions,status,run_id,review FROM samples ORDER BY created DESC LIMIT 30"):
                item = dict(row)
                item["actions"] = json.loads(item["actions"])
                item["review"] = json.loads(item["review"] or "null")
                item["active"] = item["id"] in lineage
                samples.append(item)
            counts = dict(db.execute("SELECT status,COUNT(*) FROM samples GROUP BY status").fetchall())
            trainings = []
            for row in db.execute("SELECT id,sample_id,created,finished,status,reason,metrics FROM trainings ORDER BY created DESC LIMIT 20"):
                item = dict(row)
                item["metrics"] = json.loads(item["metrics"] or "{}")
                trainings.append(item)
            return {"available": True, "enabled": self._get(db, "enabled", True), "snn_enabled": self._get(db, "snn_enabled", True),
                    "trainer_ready": self.binaries_ready(), "generation": model["generation"],
                    "neurons": len(model["readout"]), "input_features": len(model["input_weights"]) // len(model["readout"]),
                    "seed_examples": self._get(db, "seed_examples", 0), "samples_total": sum(counts.values()),
                    "training_attempts": db.execute("SELECT COUNT(*) FROM trainings WHERE status!='already_known'").fetchone()[0],
                    "promotions": db.execute("SELECT COUNT(*) FROM trainings WHERE status='promoted'").fetchone()[0],
                    "active_habits": len(lineage), "counts": counts, "samples": samples, "trainings": trainings,
                    "can_rollback": bool(db.execute("SELECT 1 FROM trainings WHERE model=? AND status='promoted'", (active,)).fetchone()), "last_rollback": self._get(db, "last_rollback"),
                    "collection_attempts": db.execute("SELECT COUNT(*) FROM collections").fetchone()[0],
                    "collection_skipped": db.execute("SELECT COUNT(*) FROM collections WHERE status='skipped'").fetchone()[0],
                    "collections": [dict(row) for row in db.execute("SELECT * FROM collections ORDER BY updated DESC LIMIT 20")],
                    "review_counts": dict(db.execute("SELECT status,COUNT(*) FROM reviews GROUP BY status").fetchall()),
                    "reviews": [{**dict(row), "assessment": json.loads(row["assessment"] or "null")}
                                for row in db.execute("SELECT * FROM reviews ORDER BY created DESC LIMIT 20")],
                    "evidence_reviews": [{**dict(row), "decisions": json.loads(row["decisions"])}
                                         for row in db.execute("SELECT * FROM evidence_reviews ORDER BY created DESC LIMIT 10")],
                    "feedback_ready": self.feedback_ready(),
                    "feedback_counts": dict(db.execute("SELECT status,COUNT(*) FROM feedback GROUP BY status").fetchall()),
                    "feedback": [{**dict(row), "active": row["training_id"] in active_trainings, "decisions": json.loads(row["decisions"] or "[]")}
                                 for row in db.execute("SELECT run_id,created,finished,status,training_id,decisions FROM feedback ORDER BY created DESC LIMIT 20")],
                    "held_scenarios": db.execute("SELECT COUNT(*) FROM feedback_holds").fetchone()[0],
                    "topology": "fixed", "mode": "experimental_supervised"}


_stores = {}
_stores_lock = threading.Lock()


def get_learning_store(settings):
    config = runtime_config(settings)
    root = Path(getattr(settings, "tlb_app_data_dir", ""))
    if config is None or not root.is_absolute():
        return None
    key = (str(root), config.worker, config.checkpoint)
    with _stores_lock:
        if key not in _stores:
            _stores[key] = LearningStore(root, config)
            _stores[key].kick()
        return _stores[key]
