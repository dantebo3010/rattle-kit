"""Validate a markdown contract: required sections and trivial ensures."""

import re

REQUIRED_SECTIONS = ("requires", "ensures", "assumptions")

TRIVIAL_PATTERNS = [
    (re.compile(r"^\s*[-*]?\s*(true|always true|it works|works correctly)\.?\s*$", re.I),
     "ensures clause is trivially true"),
    (re.compile(r"result\s+is\s+not\s+none", re.I),
     "ensures only promises a non-None result"),
    (re.compile(r"^\s*[-*]?\s*no errors?\.?\s*$", re.I),
     "ensures only promises no errors, with no stated behaviour"),
    (re.compile(r"\b(todo|fixme|tbd)\b", re.I),
     "contract contains TODO/FIXME/TBD"),
]


def _sections(markdown):
    """Split markdown into {lowercase heading: body text}."""
    sections = {}
    current = None
    for line in markdown.splitlines():
        m = re.match(r"^#{1,6}\s+(.*\S)\s*$", line)
        if m:
            current = m.group(1).strip().lower()
            sections.setdefault(current, [])
        elif current is not None:
            sections[current].append(line)
    return {k: "\n".join(v).strip() for k, v in sections.items()}


def check_contract(markdown):
    """Return a dict: ok, findings (list of strings), sections found."""
    if not isinstance(markdown, str) or not markdown.strip():
        return {"ok": False, "findings": ["contract is empty"], "sections": []}
    sections = _sections(markdown)
    findings = []
    for name in REQUIRED_SECTIONS:
        body = sections.get(name)
        if body is None:
            findings.append(f"missing section: {name.capitalize()}")
        elif not body:
            findings.append(f"empty section: {name.capitalize()}")
    ensures = sections.get("ensures", "")
    for line in ensures.splitlines():
        for pattern, message in TRIVIAL_PATTERNS:
            if pattern.search(line):
                findings.append(f"trivial ensures: {message} ({line.strip()!r})")
                break
    for name, body in sections.items():
        if name in REQUIRED_SECTIONS and re.search(r"\b(todo|fixme|tbd)\b", body, re.I) \
                and name != "ensures":
            findings.append(f"{name.capitalize()} contains TODO/FIXME/TBD")
    return {"ok": not findings, "findings": findings,
            "sections": sorted(sections)}
