"""Recognize explicit process termination in shell text, not an OS sandbox.

Inspect command positions and known shell wrappers so read-only searches for
these names remain usable. Arbitrary scripts and native code are not analysed.
"""

from __future__ import annotations

import base64
import ntpath
import re

_TOKENS = re.compile(r'''"[^"]*"|'[^']*'|[;&|(){}\n]|[^\s"';&|(){}\n]+''')
_SEPARATORS = frozenset(";&|(){}\n")
_TERMINATORS = frozenset({
    "taskkill", "tskill", "pskill", "stop-process", "spps",
    "kill", "pkill", "killall",
})
_SHELLS = frozenset({"cmd", "powershell", "pwsh", "sh", "bash", "zsh"})


def _unquote(token: str) -> str:
    if len(token) >= 2 and token[0] == token[-1] and token[0] in "\"'":
        return token[1:-1]
    return token


def _name(token: str) -> str:
    name = ntpath.basename(_unquote(token)).lower()
    return name.removesuffix(".exe")


def process_termination_command(command: str, _depth: int = 0) -> str | None:
    """Return a recognised forbidden operation without executing any text."""
    if _depth > 8:
        return "nested-shell-limit"
    segments: list[list[str]] = [[]]
    for token in _TOKENS.findall(command):
        if token in _SEPARATORS:
            if segments[-1]:
                segments.append([])
        else:
            segments[-1].append(token)
    for segment in segments:
        if not segment:
            continue
        # POSIX inline environment assignments do not change the command head.
        while segment and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", segment[0]):
            segment = segment[1:]
        if not segment:
            continue
        name = _name(segment[0])
        if name in _TERMINATORS:
            return name
        if name.endswith((".kill", ".terminate")):
            return "process-termination-method"
        args = [_unquote(token).lower() for token in segment[1:]]
        if name == "wmic" and "process" in args and "terminate" in args:
            return "wmic-process-terminate"
        if name == "invoke-cimmethod" and "terminate" in args:
            return "cim-process-terminate"
        if name not in _SHELLS:
            continue
        for index, arg in enumerate(args):
            payload = segment[index + 2:]
            if not payload:
                continue
            if name in {"powershell", "pwsh"} and arg in {
                "-encodedcommand", "-enc", "-ec", "-e",
            }:
                try:
                    body = base64.b64decode(_unquote(payload[0]), validate=True).decode("utf-16-le")
                except (ValueError, UnicodeError):
                    return "invalid-encoded-command"
            elif arg in {"-command", "-c", "/c", "/k"}:
                if _name(payload[0]) in _TERMINATORS:
                    return _name(payload[0])
                body = _unquote(payload[0])
                if len(payload) > 1:
                    body += " " + " ".join(payload[1:])
            else:
                continue
            blocked = process_termination_command(body, _depth + 1)
            if blocked:
                return blocked
    return None
