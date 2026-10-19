"""Persistence and gated signed-credit training, sharing the existing learning queue."""
import json
import math
import os
from pathlib import Path
import time
import uuid

from tlb_agent.core.snn_prefetch import task_key, workspace_key


class FeedbackStoreMixin:
    def feedback_ready(self):
        path = self._binary("reinforce")
        return path.is_file() and os.access(path, os.X_OK)

    def execution_held(self, task, root):
        with self.connect() as db:
            return bool(db.execute("SELECT 1 FROM feedback_holds WHERE scope=? AND task=?",
                                   (workspace_key(root), task_key(task))).fetchone())

    def begin_feedback(self, run_id, parent, scope, scenario):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if not self._learning_on(db) or self._get(db, "active") != parent:
                return None
            if db.execute("SELECT COUNT(*) FROM feedback WHERE status IN ('reviewing','queued','training')").fetchone()[0] >= 100:
                return None
            inserted = db.execute("INSERT OR IGNORE INTO feedback(run_id,created,status,parent,scope,task) VALUES(?,?,'reviewing',?,?,?)",
                                  (run_id, time.time(), parent, scope, scenario)).rowcount
            return self._get(db, "revision", 0) if inserted else None

    def fail_feedback(self, run_id, status):
        with self.connect() as db:
            db.execute("UPDATE feedback SET status=?,finished=? WHERE run_id=? AND status='reviewing'",
                       (status, time.time(), run_id))

    def finish_feedback(self, run_id, ticket, steps, decisions):
        from tlb_agent.core.snn_learning import _json
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM feedback WHERE run_id=? AND status='reviewing'", (run_id,)).fetchone()
            if row is None:
                return None
            status = "queued" if any(s["reward"] for s in steps) else "neutral"
            if not self._learning_on(db) or self._get(db, "revision", 0) != ticket or self._get(db, "active") != row["parent"]:
                status = "stale"
            if len(_json(steps).encode()) > 256_000:
                status = "invalid"
            db.execute("UPDATE feedback SET status=?,steps=?,decisions=?,finished=? WHERE run_id=?",
                       (status, _json(steps), _json(decisions), time.time(), run_id))
            # Immediate, explicit abstention is independent of whether a neural
            # candidate passes replay. Fresh independently reviewed learning may clear it.
            if status == "queued" and any(s["reward"] < 0 for s in steps):
                lineage = self._lineage(db)
                for sample in db.execute("SELECT id,task,review FROM samples WHERE review IS NOT NULL"):
                    reviewed = json.loads(sample["review"])
                    if sample["id"] in lineage and reviewed.get("scope") == row["scope"] and task_key(sample["task"]) == row["task"]:
                        db.execute("INSERT OR REPLACE INTO feedback_superseded VALUES(?,?)", (sample["id"], run_id))
                db.execute("INSERT OR REPLACE INTO feedback_holds VALUES(?,?,?)", (row["scope"], row["task"], run_id))
                self._set(db, "revision", self._get(db, "revision", 0) + 1)
        self.kick()
        return {"status": status, "rewards": sum(s["reward"] == 1 for s in steps),
                "penalties": sum(s["reward"] == -1 for s in steps)}

    def _feedback_pending(self, db):
        return self.feedback_ready() and db.execute("SELECT 1 FROM feedback WHERE status='queued'").fetchone()

    def _feedback_one(self):
        from tlb_agent.core.snn_learning import _write, _json
        if not self.feedback_ready():
            return False
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if not self._learning_on(db):
                return False
            row = db.execute("SELECT * FROM feedback WHERE status='queued' ORDER BY created LIMIT 1").fetchone()
            if row is None:
                return False
            parent = self._get(db, "active")
            if parent != row["parent"]:
                db.execute("UPDATE feedback SET status='stale',finished=? WHERE run_id=?", (time.time(), row["run_id"]))
                return True
            revision = self._get(db, "revision", 0)
            identity = uuid.uuid4().hex
            db.execute("UPDATE feedback SET status='training' WHERE run_id=?", (row["run_id"],))
            db.execute("INSERT INTO trainings(id,created,status,parent) VALUES(?,?,'training',?)", (identity, time.time(), parent))
            anchors = self._get(db, "anchors", [])
            lineage = self._lineage(db)
            for sample in db.execute("SELECT id,demo FROM samples ORDER BY created DESC"):
                if sample["id"] in lineage:
                    anchors.append(json.loads(sample["demo"]))
                    if len(anchors) >= 94:
                        break
        folder = self.root / identity
        model = folder / "policy.json"
        status, reason, metrics = "error", "feedback_training_failed", {}
        try:
            folder.mkdir()
            steps = json.loads(row["steps"])
            credit = folder / "credit.json"
            _write(credit, steps)
            before_old = self._evaluate(parent, anchors, folder, "before-old")
            base = json.loads(Path(parent).read_text())
            library = [a for a in base.get("candidate_actions", []) if a["scope"] == row["scope"]]
            probes = self._candidate_replay(anchors, library)
            before_options = self._evaluate(parent, probes, folder, "before-options")
            self._command("reinforce", parent, credit, model)
            candidate = json.loads(model.read_text())
            if candidate.get("parent") != base["generation"] or candidate.get("generation") != base["generation"] + 1:
                raise ValueError("invalid_lineage")
            candidate["candidate_actions"] = base.get("candidate_actions", [])
            permits = base.get("execution_prefixes", [])
            # Negative credit cannot create an alternative tool route.
            if any(s["reward"] < 0 for s in steps):
                permits = [p for p in permits if (p.get("scope"), p.get("task")) != (row["scope"], row["task"])]
            candidate["execution_prefixes"] = permits
            _write(model, candidate)
            # Independent reload measures both checkpoints on the exact states.
            before = self._command("reinforce", parent, credit)["before"]
            after = self._command("reinforce", model, credit)["before"]
            if (len(before) != len(steps) or len(after) != len(steps)
                    or any(type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v <= 1 for v in [*before, *after])):
                raise ValueError("invalid_credit_metrics")
            after_old = self._evaluate(model, anchors, folder, "after-old")
            after_options = self._evaluate(model, probes, folder, "after-options")
            retained = all(not a or b for a, b in zip(before_old, after_old))
            options_retained = all(not a or b for a, b in zip(before_options, after_options))
            shifted = all(s["reward"] == 0 or (b - a) * s["reward"] > 1e-8 for s, a, b in zip(steps, before, after))
            changed = base["readout"] != candidate["readout"]
            metrics = {"credit_before": before, "credit_after": after, "rewards": sum(s["reward"] == 1 for s in steps),
                       "penalties": sum(s["reward"] == -1 for s in steps), "old_before": sum(before_old),
                       "old_after": sum(after_old), "old_total": len(after_old)}
            if shifted and changed and retained and options_retained:
                self._manifest(model)
                status, reason = "promoted", "signed_credit_old_replay_retained"
            else:
                status, reason = "rejected", "old_replay_regression" if not retained else "old_candidate_regression" if not options_retained else "credit_not_improved"
        except Exception as exc:
            reason = str(exc)[:120] if isinstance(exc, (RuntimeError, ValueError)) else type(exc).__name__
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if status == "promoted" and (not self._learning_on(db) or self._get(db, "active") != parent or self._get(db, "revision", 0) != revision):
                status, reason = "rejected", "active_model_or_learning_changed"
            if status == "promoted":
                self._set(db, "active", str(model))
            db.execute("UPDATE feedback SET status=?,finished=?,training_id=? WHERE run_id=?", (status, time.time(), identity, row["run_id"]))
            db.execute("UPDATE trainings SET status=?,reason=?,finished=?,model=?,metrics=? WHERE id=?",
                       (status, reason, time.time(), str(model) if model.exists() else None, _json(metrics), identity))
        return True
