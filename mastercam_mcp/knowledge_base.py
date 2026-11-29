"""Markdown guides shipped with the server, served by the ``knowledge`` tool."""

from __future__ import annotations

import re
from importlib import resources


def _dir():
    return resources.files("mastercam_mcp").joinpath("knowledge")


def topics() -> list[str]:
    names = [p.name[:-3] for p in _dir().iterdir() if p.name.endswith(".md")]
    return sorted(n for n in names if n != "index")


def read(topic: str = "index") -> str:
    name = topic.strip().lower().removesuffix(".md")
    if not re.fullmatch(r"[a-z0-9_-]+", name) or (name != "index" and name not in topics()):
        raise KeyError(name)
    return _dir().joinpath(name + ".md").read_text(encoding="utf-8")


def search(term: str, context: int = 1, limit: int = 40) -> list[dict]:
    """Lines containing ``term`` as a phrase first, then lines containing all its words (case-insensitive)."""
    phrase = " ".join(term.lower().split())
    words = phrase.split()
    if not words:
        return []
    pattern = re.compile(r"(?<![a-z0-9])" + r"\s+".join(map(re.escape, words)) + r"(?![a-z0-9])")
    exact: list[dict] = []
    loose: list[dict] = []
    for name in ["index", *topics()]:
        lines = read(name).splitlines()
        for i, line in enumerate(lines):
            low = line.lower()
            bucket = exact if pattern.search(low) else loose if all(w in low for w in words) else None
            if bucket is not None:
                lo, hi = max(0, i - context), min(len(lines), i + context + 1)
                bucket.append({"topic": name, "line": i + 1, "text": "\n".join(lines[lo:hi])})
    return (exact + loose)[:limit]
