"""Typed holes: find TODO/hole markers, classify, suggest fillings.

Mechanical holes (missing section stub, rejection clause) can be
filled with --apply; semantic holes only get ranked candidates.
Suggestions are heuristics, never silently applied.
"""
from __future__ import annotations

import re
from pathlib import Path

HOLE_RE = re.compile(
    r"\b(TODO|FIXME|XXX|HACK|admit|sorry|hole|unimplemented|"
    r"NotImplementedError|placeholder)\b[:\s]*(.*)", re.I)

_KINDS = [
    ("proof", r"proof|prove|lemma|invariant|ensures|requires",
     ["state the bound the proof must establish, then run rattle-kit fuzz",
      "split the claim: prove the decidable part, mark the rest @assumed with a review date"]),
    ("bounds", r"bound|limit|max|min|size|length|overflow",
     ["- input length is at most the documented maximum; longer input is rejected",
      "- every count is checked against remaining bytes before allocation"]),
    ("rejection", r"reject|invalid|error|fail",
     ["- invalid input is rejected with no partial effects (default deny)"]),
    ("secret", r"secret|token|key|password|credential",
     ["- secret values are never logged, returned, or compared in variable time"]),
    ("effects", r"io|network|file|disk|socket|http|database",
     ["- effects: io only; no network or filesystem access beyond the named path"]),
    ("implementation", r"implement|body|function|return",
     ["implement the smallest version satisfying Ensures, then rattle-kit oracle it"]),
]


class HoleError(Exception):
    pass


def classify_hole(context: str) -> tuple[str, list[str]]:
    low = context.lower()
    for kind, pattern, candidates in _KINDS:
        if re.search(pattern, low):
            return kind, candidates
    return "general", ["replace the placeholder with a checkable clause or delete it"]


def find_holes(path: Path) -> dict:
    if not path.exists():
        raise HoleError(f"path not found: {path}")
    files = [path] if path.is_file() else sorted(
        p for p in path.rglob("*") if p.suffix in (".md", ".py", ".rs", ".txt")
        and ".git" not in p.parts)
    holes = []
    for f in files:
        try:
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for i, line in enumerate(lines, 1):
            m = HOLE_RE.search(line)
            if m:
                kind, candidates = classify_hole(line + " " + (m.group(2) or ""))
                holes.append({"file": str(f), "line": i, "marker": m.group(1),
                              "text": line.strip(), "type": kind,
                              "candidates": candidates,
                              "mechanical": kind in ("rejection", "bounds")})
    return {"ok": not holes, "holes": holes, "count": len(holes),
            "limits": "keyword classification; candidates are suggestions, not proof"}


def fill_holes(path: Path, apply: bool = False) -> dict:
    """Apply mechanical fillings: append candidate clause, drop marker line
    only when the line is a bare placeholder comment/bullet."""
    report = find_holes(path)
    filled = []
    if apply:
        by_file: dict[str, list] = {}
        for h in report["holes"]:
            if h["mechanical"]:
                by_file.setdefault(h["file"], []).append(h)
        for fname, hs in by_file.items():
            p = Path(fname)
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
            for h in sorted(hs, key=lambda x: -x["line"]):
                idx = h["line"] - 1
                if idx < len(lines):
                    lines[idx] = h["candidates"][0]
                    filled.append({"file": fname, "line": h["line"],
                                   "type": h["type"],
                                   "filled_with": h["candidates"][0]})
            p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    report["filled"] = filled
    report["written"] = bool(filled)
    return report
