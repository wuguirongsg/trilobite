"""Deterministic plain speech text; never mutates the stored chat response."""
from __future__ import annotations

import re

_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u231A\u231B\u2328\u23CF"
                    "\u23E9-\u23F3\u23F8-\u23FA\u25AA\u25AB\u25B6\u25C0\u25FB-\u25FE"
                    "\u2B05-\u2B07\u2B1B\u2B1C\u2B50\u2B55\u3030\u303D\u3297\u3299"
                    "\u200D\uFE0E\uFE0F\u20E3\U000E0020-\U000E007F]")


def spoken_text(text: str) -> str:
    """Remove presentation markup while retaining prose and common arithmetic.

    Called on complete phrases, not model deltas: split emphasis markers can
    still be stripped without waiting for the entire answer to finish.
    """
    text = re.sub(r"!?\[([^\]\n]*)\]\(https?://[^\s)]*\)", r"\1", text)
    text = re.sub(r"(?m)^\s{0,3}`{3,}[^\n]*", "", text)
    text = re.sub(r"(?m)^\s{0,3}(?:#{1,6}|>)\s+", "", text)
    text = re.sub(r"(?m)^\s*(?:[-+*]|[•●○◆◇▪■□►▶])\s+(?:\[[ xX]\]\s*)?", "", text)
    text = re.sub(r"(?m)^\s*(\d+)[.)、]\s+", r"\1，", text)
    # Convert mathematical uses before removing Markdown asterisks. Keep
    # ordinary +, -, %, units, C++/C# and file_name identifiers untouched.
    text = re.sub(r"([A-Za-z0-9)]+)\s*\*\*\s*([+-]?\d+(?:\.\d+)?)", r"\1的\2次方", text)
    text = re.sub(r"(?<=[A-Za-z0-9)])\s*\*\s*(?=[A-Za-z0-9(+-])", "乘以", text)
    text = re.sub(r"(?<=\d)\s*~\s*(?=[+-]?\d)", "到", text)
    text = re.sub(r"(?<!\w)_{1,2}(?=\S)(.+?)_{1,2}(?!\w)", r"\1", text)
    text = re.sub(r"[*`~]", "", text)
    text = _EMOJI.sub("", text)
    text = " ".join(text.split())
    # Decoration-only phrases must not produce a TTS request or audio segment.
    return text if any(char.isalnum() for char in text) else ""
