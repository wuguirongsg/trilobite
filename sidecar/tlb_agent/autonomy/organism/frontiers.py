"""Frontier discovery and slot management.

A Frontier is an object that is not yet well understood and has at least one
executable sampling action. ``WorkspaceScanner`` enumerates whitelist text
files under an allowed root; ``FrontierPool`` keeps up to 128 frontiers and
binds at most 8 to the SNN's visible slots, rotating only when no episode is
active and a slot is due.
"""

from __future__ import annotations

import hashlib
import os
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .models import Frontier, FrontierStatus
from .service import FrontierView

MAX_FILES = 200
MAX_FILE_BYTES = 256 * 1024
POOL_LIMIT = 128
VISIBLE_SLOTS = 8
ROTATION_INTERVAL_SECONDS = 600.0

TEXT_SUFFIXES = {
    ".md",
    ".markdown",
    ".txt",
    ".rst",
    ".json",
    ".toml",
    ".yaml",
    ".yml",
    ".ini",
    ".cfg",
    ".csv",
    ".py",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".rs",
    ".go",
    ".java",
    ".c",
    ".h",
    ".cpp",
    ".sh",
    ".sql",
    ".html",
    ".css",
}

EXCLUDED_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    "dist",
    "build",
    "out",
    "target",
    ".venv",
    "venv",
    "__pycache__",
    ".next",
    ".cache",
    ".pnpm-store",
    ".trilobite",
    ".inknote",
}

EXCLUDED_NAME_HINTS = (
    "secret",
    "credential",
    "password",
    "passwd",
    "token",
    "apikey",
    "api_key",
    ".pem",
    ".key",
    "id_rsa",
    ".env",
)


class WorkspaceScanner:
    """Enumerate a bounded, deterministic set of whitelist text files."""

    def __init__(
        self,
        root: Path,
        *,
        max_files: int = MAX_FILES,
        max_file_bytes: int = MAX_FILE_BYTES,
        seed: int = 0,
        scope: tuple[str, ...] = (),
    ) -> None:
        self.root = Path(root)
        self.max_files = max(1, int(max_files))
        self.max_file_bytes = max(1, int(max_file_bytes))
        self.seed = int(seed)
        self.scope = tuple(str(item).strip() for item in scope if str(item).strip())

    def scan(self) -> list[Frontier]:
        candidates = self._candidates()
        if len(candidates) > self.max_files:
            rng = random.Random(self.seed)
            candidates = sorted(rng.sample(candidates, self.max_files))
        frontiers: list[Frontier] = []
        for path in candidates:
            frontier = self._frontier(path)
            if frontier is not None:
                frontiers.append(frontier)
        return frontiers

    def _candidates(self) -> list[Path]:
        if not self.root.is_dir():
            return []
        found: list[Path] = []
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames[:] = [
                name
                for name in dirnames
                if not name.startswith(".") and name not in EXCLUDED_DIRS
            ]
            base = Path(dirpath)
            for filename in filenames:
                path = base / filename
                if self._excluded(path):
                    continue
                if path.suffix.lower() not in TEXT_SUFFIXES:
                    continue
                if not self._in_scope(path):
                    continue
                found.append(path)
        found.sort(key=lambda item: item.relative_to(self.root).as_posix())
        return found

    def _in_scope(self, path: Path) -> bool:
        if not self.scope:
            return True
        relative = path.relative_to(self.root).as_posix()
        return any(
            relative == prefix or relative.startswith(prefix.rstrip("/") + "/")
            for prefix in self.scope
        )

    def _excluded(self, path: Path) -> bool:
        try:
            relative = path.relative_to(self.root)
        except ValueError:
            return True
        for part in relative.parts[:-1]:
            if part.startswith(".") or part in EXCLUDED_DIRS:
                return True
        name = relative.name.lower()
        if name.startswith("."):
            return True
        return any(hint in name for hint in EXCLUDED_NAME_HINTS)

    def _frontier(self, path: Path) -> Frontier | None:
        relative = path.relative_to(self.root).as_posix()
        try:
            raw = path.read_bytes()[: self.max_file_bytes]
        except OSError:
            return None
        digest = hashlib.sha256(raw).hexdigest()
        return Frontier(
            id="ws-" + hashlib.sha1(relative.encode("utf-8")).hexdigest()[:16],
            source_ref=relative,
            content_version=f"sha256:{digest}",
            slot_epoch=0,
        )


@dataclass
class FrontierPool:
    """Persistent frontier set plus the SNN's visible slot bindings."""

    limit: int = POOL_LIMIT
    visible_slots: int = VISIBLE_SLOTS
    rotation_interval: float = ROTATION_INTERVAL_SECONDS
    frontiers: dict[str, Frontier] = field(default_factory=dict)
    slots: list[str | None] = field(default_factory=list)
    last_sampled: dict[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.slots:
            self.slots = [None] * self.visible_slots

    def add(self, frontier: Frontier) -> bool:
        existing = next(
            (
                item
                for item in self.frontiers.values()
                if item.source_ref == frontier.source_ref
            ),
            None,
        )
        if existing is not None:
            if existing.content_version == frontier.content_version:
                return False
            from dataclasses import replace

            self.frontiers[existing.id] = replace(
                existing, content_version=frontier.content_version
            )
            return True
        if len(self.frontiers) >= self.limit:
            return False
        self.frontiers[frontier.id] = frontier
        self._reconcile(now=0.0, has_active_episode=True)
        return True

    def visible(self) -> list[FrontierView]:
        views: list[FrontierView] = []
        for slot, frontier_id in enumerate(self.slots):
            if frontier_id is None:
                continue
            frontier = self.frontiers.get(frontier_id)
            if frontier is None:
                continue
            views.append(
                FrontierView(
                    id=frontier_id,
                    slot_epoch=frontier.slot_epoch,
                    source_ref=frontier.source_ref,
                )
            )
        return views

    def mark_sampled(self, frontier_id: str, now: float) -> None:
        self.last_sampled[str(frontier_id)] = float(now)

    def reconcile(
        self, *, now: float, has_active_episode: bool
    ) -> list[dict[str, Any]]:
        """Fill empty slots, and rotate due ones only when idle."""
        return self._reconcile(now=now, has_active_episode=has_active_episode)

    def _reconcile(self, *, now: float, has_active_episode: bool) -> list[dict[str, Any]]:
        rotations: list[dict[str, Any]] = []
        bound = {frontier_id for frontier_id in self.slots if frontier_id}
        for slot in range(len(self.slots)):
            if self.slots[slot] is None:
                candidate = self._oldest_unbound(bound)
                if candidate is not None:
                    self.slots[slot] = candidate.id
                    bound.add(candidate.id)
                    rotations.append(
                        {
                            "slot": slot,
                            "from": None,
                            "to": candidate.id,
                            "reason": "empty_slot",
                        }
                    )
        if has_active_episode:
            return rotations
        for slot in range(len(self.slots)):
            frontier_id = self.slots[slot]
            if frontier_id is None:
                continue
            last = self.last_sampled.get(frontier_id, 0.0)
            if now - last < self.rotation_interval:
                continue
            candidate = self._oldest_unbound(bound, now=now, require_due=True)
            if candidate is None:
                continue
            self.frontiers[frontier_id] = _with_epoch(
                self.frontiers[frontier_id],
                self.frontiers[frontier_id].slot_epoch + 1,
            )
            self.slots[slot] = candidate.id
            bound.discard(frontier_id)
            bound.add(candidate.id)
            # Cool down the evicted frontier so it cannot immediately return.
            self.last_sampled[frontier_id] = now
            rotations.append(
                {
                    "slot": slot,
                    "from": frontier_id,
                    "to": candidate.id,
                    "reason": "rotation",
                }
            )
        return rotations

    def _oldest_unbound(
        self,
        bound: set[str],
        *,
        now: float | None = None,
        require_due: bool = False,
    ) -> Frontier | None:
        candidates = [
            frontier
            for frontier_id, frontier in self.frontiers.items()
            if frontier_id not in bound and frontier.status is FrontierStatus.ACTIVE
        ]
        if require_due and now is not None:
            candidates = [
                frontier
                for frontier in candidates
                if now - self.last_sampled.get(frontier.id, 0.0)
                >= self.rotation_interval
            ]
        if not candidates:
            return None
        candidates.sort(key=lambda item: (self.last_sampled.get(item.id, 0.0), item.id))
        return candidates[0]


def _with_epoch(frontier: Frontier, epoch: int) -> Frontier:
    from dataclasses import replace

    return replace(frontier, slot_epoch=epoch)


__all__ = [
    "EXCLUDED_DIRS",
    "EXCLUDED_NAME_HINTS",
    "MAX_FILES",
    "MAX_FILE_BYTES",
    "POOL_LIMIT",
    "ROTATION_INTERVAL_SECONDS",
    "TEXT_SUFFIXES",
    "VISIBLE_SLOTS",
    "FrontierPool",
    "WorkspaceScanner",
]
