"""Canonical formatter for contract markdown.

Zero-option, deterministic, idempotent: canonical section order
(Requires, Ensures, Failure modes, Assumptions, What a proof must
cover), canonical ``##`` section headings, ``-`` list markers, no
trailing whitespace, one blank line between blocks, final newline.
Content is never rewritten, only layout. Code fences are untouched.
"""

from __future__ import annotations

import difflib
import re
from pathlib import Path

CANONICAL = [
    ("requires", "Requires"),
    ("ensures", "Ensures"),
    ("failure_modes", "Failure modes"),
    ("assumptions", "Assumptions"),
    ("proof", "What a proof must cover"),
]
_ORDER = {key: i for i, (key, _) in enumerate(CANONICAL)}
_TITLES = dict(CANONICAL)

_ALIASES = {
    "requires": "requires", "preconditions": "requires",
    "precondition": "requires",
    "ensures": "ensures", "postconditions": "ensures",
    "postcondition": "ensures", "guarantees": "ensures",
    "failure modes": "failure_modes", "failure mode": "failure_modes",
    "failures": "failure_modes", "errors": "failure_modes",
    "error handling": "failure_modes", "rejection": "failure_modes",
    "assumptions": "assumptions", "assumption": "assumptions",
    "what a proof must cover": "proof",
    "what the proof must cover": "proof", "proof obligations": "proof",
}

_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_BULLET = re.compile(r"^(\s*)[*+]\s+(.*)$")


def _canonical_key(title: str) -> str | None:
    norm = re.sub(r"\s+", " ", re.sub(r"[^a-z ]", "", title.lower())).strip()
    if norm in _ALIASES:
        return _ALIASES[norm]
    # e.g. "Failure modes to name in the contract"
    for alias, key in _ALIASES.items():
        if norm.startswith(alias + " "):
            return key
    return None


def _clean_body(lines: list[str], preamble: bool = False) -> list[str]:
    out: list[str] = []
    in_fence = False
    for raw in lines:
        line = raw.rstrip()
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            out.append(line)
            continue
        if in_fence:
            out.append(raw.rstrip("\n"))
            continue
        heading = _HEADING.match(line)
        if heading and not preamble:
            # sub-heading inside a section: canonical level 3
            line = "### " + heading.group(2).strip()
        else:
            bullet = _BULLET.match(line)
            if bullet:
                line = f"{bullet.group(1)}- {bullet.group(2)}"
        if line == "" and (not out or out[-1] == ""):
            continue
        out.append(line)
    while out and out[-1] == "":
        out.pop()
    while out and out[0] == "":
        out.pop(0)
    return out


def format_contract(text: str) -> str:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    preamble: list[str] = []
    sections: dict[str, list[str]] = {}
    extras: list[tuple[str, list[str]]] = []  # non-canonical sections, in order
    current: list[str] | None = None
    in_fence = False
    for raw in lines:
        line = raw.rstrip()
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        heading = None if in_fence else _HEADING.match(line)
        if heading and len(heading.group(1)) <= 3:
            key = _canonical_key(heading.group(2))
            if key is not None:
                current = sections.setdefault(key, [])
                continue
            if len(heading.group(1)) == 2 and (sections or extras):
                # Non-canonical section after contracts began: keep it,
                # after the canonical ones, heading level 2.
                body: list[str] = []
                extras.append((heading.group(2).strip(), body))
                current = body
                continue
        if current is None:
            preamble.append(raw)
        else:
            current.append(raw)

    blocks: list[str] = []
    head = _clean_body(preamble, preamble=True)
    if head:
        blocks.append("\n".join(head))
    for key, _ in sorted(sections.items(), key=lambda kv: _ORDER[kv[0]]):
        body = _clean_body(sections[key])
        block = f"## {_TITLES[key]}"
        if body:
            block += "\n\n" + "\n".join(body)
        blocks.append(block)
    for title, body_lines in extras:
        body = _clean_body(body_lines)
        block = f"## {title}"
        if body:
            block += "\n\n" + "\n".join(body)
        blocks.append(block)
    return "\n\n".join(blocks) + "\n" if blocks else ""


def diff_summary(before: str, after: str) -> dict:
    diff = list(difflib.unified_diff(
        before.splitlines(), after.splitlines(), lineterm="", n=0))
    added = [d[1:] for d in diff if d.startswith("+") and not d.startswith("+++")]
    removed = [d[1:] for d in diff if d.startswith("-") and not d.startswith("---")]
    return {
        "lines_added": len(added),
        "lines_removed": len(removed),
        "first_changes": (removed[:3] + added[:3])[:6],
    }


def collect_markdown(path: Path) -> list[Path]:
    if path.is_file():
        return [path]
    return sorted(
        p for p in path.rglob("*.md")
        if not any(part in {".git", "__pycache__", "node_modules"}
                   for part in p.parts)
    )


def format_path(path: Path, check: bool) -> dict:
    files = []
    for file in collect_markdown(path):
        before = file.read_text(encoding="utf-8", errors="replace")
        after = format_contract(before)
        changed = before != after
        entry = {"file": str(file), "changed": changed}
        if changed:
            entry["diff"] = diff_summary(before, after)
            if not check:
                file.write_text(after, encoding="utf-8")
        files.append(entry)
    return {
        "ok": not (check and any(f["changed"] for f in files)),
        "check": check,
        "files": files,
        "changed": sum(1 for f in files if f["changed"]),
    }
