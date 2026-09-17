"""Read-only repository probe: git state, manifests, candidate verify commands.

Deterministic and non-mutating. Git is invoked as an argument vector (never
through a shell) with a short timeout. Candidate commands are *suggestions with
sources* and are never executed here.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from tlb_agent.context.project_instructions import find_git_root

GIT_TIMEOUT = 3.0
MANIFEST_NAMES = ("package.json", "Cargo.toml", "pyproject.toml", "Makefile", "go.mod")
_LOCKFILES = (("pnpm-lock.yaml", "pnpm"), ("yarn.lock", "yarn"), ("package-lock.json", "npm"))


@dataclass
class CandidateCommand:
    kind: str
    command: str
    source: str


@dataclass
class RepoProbe:
    repo_root: str
    vcs_kind: str = "none"
    branch: str = ""
    head: str = ""
    dirty_paths: list[str] = field(default_factory=list)
    manifests: list[str] = field(default_factory=list)
    candidate_commands: list[CandidateCommand] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _git(root: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip()


def _package_manager(root: Path) -> str:
    for name, manager in _LOCKFILES:
        if (root / name).is_file():
            return manager
    return "npm"


def _candidate_commands(root: Path) -> list[CandidateCommand]:
    commands: list[CandidateCommand] = []
    package = root / "package.json"
    if package.is_file():
        try:
            scripts = json.loads(package.read_text(encoding="utf-8")).get("scripts", {})
        except (OSError, ValueError):
            scripts = {}
        manager = _package_manager(root)
        if isinstance(scripts, dict):
            for kind in ("test", "lint", "typecheck", "build"):
                if kind in scripts:
                    commands.append(
                        CandidateCommand(kind=kind, command=f"{manager} run {kind}", source="manifest")
                    )
    if (root / "Cargo.toml").is_file():
        commands.append(CandidateCommand(kind="test", command="cargo test", source="ecosystem"))
        commands.append(CandidateCommand(kind="build", command="cargo build", source="ecosystem"))
    if (root / "pyproject.toml").is_file():
        commands.append(CandidateCommand(kind="test", command="pytest", source="ecosystem"))
    return commands


def probe_repo(workspace_root: str | Path) -> RepoProbe:
    root = Path(workspace_root).expanduser().resolve()
    git_root = find_git_root(root)
    probe = RepoProbe(repo_root=str(git_root or root))
    if not root.is_dir():
        return probe

    probe.manifests = [name for name in MANIFEST_NAMES if (root / name).is_file()]
    probe.candidate_commands = _candidate_commands(root)

    if git_root is None:
        return probe

    check_root = git_root
    if _git(check_root, "rev-parse", "--show-toplevel"):
        probe.vcs_kind = "git"
    branch = _git(check_root, "rev-parse", "--abbrev-ref", "HEAD")
    if branch:
        probe.branch = branch
    head = _git(check_root, "rev-parse", "HEAD")
    if head:
        probe.head = head
    status = _git(check_root, "status", "--porcelain")
    if status:
        for line in status.splitlines():
            path = line[3:].strip() if len(line) > 3 else ""
            if path:
                probe.dirty_paths.append(path)
    if probe.vcs_kind == "none":
        probe.warnings.append("git directory present but probe failed")
    return probe


def repo_context_identity(probe: RepoProbe) -> tuple[str, ...]:
    """Stable identity for the full repo context, excluding volatile Git state.

    Branch, HEAD, and dirty paths are refreshed by ``format_repo_state`` every
    turn. They must not make the full repository card look newly loaded after
    each commit.
    """
    return (
        probe.repo_root,
        probe.vcs_kind,
        ",".join(probe.manifests),
        ";".join(
            f"{candidate.kind}:{candidate.command}:{candidate.source}"
            for candidate in probe.candidate_commands
        ),
        ";".join(probe.warnings),
    )


def format_repo_section(probe: RepoProbe) -> str:
    if probe.vcs_kind == "none" and not probe.manifests:
        return ""
    lines: list[str] = []
    if probe.vcs_kind == "git":
        lines.append(f"- repo_root: {probe.repo_root}")
        lines.append(f"- branch: {probe.branch or 'unknown'}")
        lines.append(f"- HEAD: {probe.head[:12] if probe.head else 'unknown'}")
        lines.append(f"- dirty_paths: {len(probe.dirty_paths)}")
    if probe.manifests:
        lines.append(f"- manifests: {', '.join(probe.manifests)}")
    if probe.candidate_commands:
        rendered = "; ".join(f"{c.command}({c.source})" for c in probe.candidate_commands[:6])
        lines.append(f"- suggested_verify: {rendered}")
    return "【代码仓库状态（只读探测，未执行任何命令）】\n" + "\n".join(lines)


def format_repo_state(probe: RepoProbe) -> str:
    """Compact state line for turns after the full repo section was injected."""
    if probe.vcs_kind == "none" and not probe.manifests:
        return ""
    parts: list[str] = []
    if probe.vcs_kind == "git":
        parts.append(f"branch {probe.branch or 'unknown'}")
        parts.append(f"HEAD {(probe.head[:12] if probe.head else 'unknown')}")
        parts.append(f"dirty {len(probe.dirty_paths)}")
    if probe.manifests:
        parts.append("manifests " + ", ".join(probe.manifests))
    return "【代码仓库状态（本对话已加载）】\n- " + "；".join(parts)


def repo_event(probe: RepoProbe) -> dict:
    return {
        "type": "repo_status",
        "repoRoot": probe.repo_root,
        "vcs": {
            "kind": probe.vcs_kind,
            "branch": probe.branch,
            "head": probe.head,
            "dirty": len(probe.dirty_paths),
            "dirtyPaths": probe.dirty_paths[:50],
        },
        "manifests": probe.manifests,
        "candidateCommands": [
            {"kind": c.kind, "command": c.command, "source": c.source}
            for c in probe.candidate_commands
        ],
        "warnings": probe.warnings,
    }
