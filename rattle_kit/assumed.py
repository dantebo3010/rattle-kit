"""Verification slider: @assumed tracking with expiry.

Levels, weakest to strongest: assumed < tested < fuzzed < proved.
An @assumed marker must carry a review date:

    @assumed(review-by: 2027-01-31) clock is monotonic

Expired or undated assumptions fail, so the slider cannot silently
rot. Scanning is textual; it finds markers, it does not judge truth.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

LEVELS = ("assumed", "tested", "fuzzed", "proved")
MARKER = re.compile(
    r"@assumed(?:\(\s*review-by:\s*(\d{4}-\d{2}-\d{2})\s*\))?\s*:?\s*(.*)")


class AssumedError(Exception):
    pass


def scan_assumed(path: Path, today: date | None = None) -> dict:
    if not path.exists():
        raise AssumedError(f"path not found: {path}")
    today = today or date.today()
    files = [path] if path.is_file() else sorted(
        p for p in path.rglob("*")
        if p.suffix in (".md", ".py", ".rs", ".txt", ".json")
        and ".git" not in p.parts and ".rattle-cache" not in p.parts)
    items = []
    for f in files:
        try:
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for i, line in enumerate(lines, 1):
            m = MARKER.search(line)
            if not m:
                continue
            review_by = m.group(1)
            if review_by is None:
                status = "undated"
            else:
                try:
                    status = "expired" if date.fromisoformat(review_by) < today else "current"
                except ValueError:
                    status = "undated"
            items.append({"file": str(f), "line": i, "level": "assumed",
                          "review_by": review_by, "status": status,
                          "text": (m.group(2) or "").strip()})
    bad = [i for i in items if i["status"] != "current"]
    return {"ok": not bad, "levels": list(LEVELS), "assumptions": items,
            "count": len(items), "expired_or_undated": len(bad),
            "today": today.isoformat(),
            "limits": "textual scan; an unexpired assumption is still unproved"}
