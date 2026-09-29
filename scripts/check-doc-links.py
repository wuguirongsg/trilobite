#!/usr/bin/env python3
"""Check relative Markdown links resolve to existing files.

Scope: repository Markdown, excluding vendored/generated directories and the
harness-managed ``.harness/`` tree (tool-owned content, upgraded externally).
Fenced code blocks and inline code spans are ignored so illustrative paths like
``![]( .inknote/assets/... )`` are not reported.

Exit code is non-zero when any link target is missing.
"""

from __future__ import annotations

import os
import re
import sys

EXCLUDE_DIRS = {
    ".git",
    ".venv",
    "node_modules",
    "dist",
    "target",
    "__pycache__",
    ".harness",
}

# [text](target) and ![alt](target); target may carry a title after whitespace.
LINK = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
FENCE = re.compile(r"```.*?```", re.DOTALL)
INLINE_CODE = re.compile(r"`[^`]*`")
SKIP_PREFIXES = ("http://", "https://", "mailto:", "tel:", "#")
PLACEHOLDER = ("...", "{{", "<")


def strip_code(text: str) -> str:
    return INLINE_CODE.sub("", FENCE.sub("", text))


def check(root: str) -> list[tuple[str, str]]:
    broken: list[tuple[str, str]] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in EXCLUDE_DIRS]
        for name in filenames:
            if not name.endswith(".md"):
                continue
            path = os.path.join(dirpath, name)
            try:
                text = open(path, encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            for match in LINK.finditer(strip_code(text)):
                target = match.group(1).strip()
                if target.startswith(SKIP_PREFIXES) or any(p in target for p in PLACEHOLDER):
                    continue
                target = target.split(" ", 1)[0].strip("<>").split("#", 1)[0].strip()
                if not target:
                    continue
                if target.startswith("/"):
                    resolved = os.path.join(root, target.lstrip("/"))
                else:
                    resolved = os.path.normpath(os.path.join(dirpath, target))
                if not os.path.exists(resolved):
                    broken.append((os.path.relpath(path, root), match.group(0)))
    return broken


def main() -> int:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    broken = check(root)
    if not broken:
        print("doc links: OK")
        return 0
    print(f"doc links: {len(broken)} broken reference(s)")
    for path, link in broken:
        print(f"  {path}: {link}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
