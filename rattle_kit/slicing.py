"""Semantic slicing + structured editing of contract markdown.

Slice: return only the sections relevant to a query, so an agent
spends tokens on the clauses it needs, not the whole contract.
Edit: replace one named section's body and re-lint, so agents edit
structure, not raw text offsets. Keyword scoring, deterministic;
relevance is heuristic, the returned text is verbatim.
"""
from __future__ import annotations

import re

from .contractfmt import CANONICAL, _canonical_key
from .contractlint import lint_text

_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_WORD = re.compile(r"[a-z0-9]+")
_STOP = {"the", "a", "an", "is", "are", "to", "of", "for", "and", "or",
         "in", "on", "with", "what", "how", "does", "do", "when"}


def parse_sections(text: str) -> list[dict]:
    """Split markdown into preamble + headed sections (verbatim)."""
    sections, current = [], {"title": "", "key": None, "level": 0, "lines": []}
    in_fence = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        m = None if in_fence else _HEADING.match(line)
        if m and len(m.group(1)) <= 2:
            sections.append(current)
            title = m.group(2).strip()
            current = {"title": title, "key": _canonical_key(title),
                       "level": len(m.group(1)), "lines": []}
        else:
            current["lines"].append(line)
    sections.append(current)
    for s in sections:
        s["body"] = "\n".join(s["lines"]).strip("\n")
        del s["lines"]
    return [s for s in sections if s["title"] or s["body"].strip()]


def _terms(query: str) -> list[str]:
    return [w for w in _WORD.findall(query.lower()) if w not in _STOP]


def slice_contract(text: str, query: str, max_sections: int = 3) -> dict:
    terms = _terms(query)
    scored = []
    for s in parse_sections(text):
        hay_title = s["title"].lower()
        hay_body = s["body"].lower()
        score, hits = 0, []
        for t in terms:
            if t in hay_title:
                score += 3; hits.append(t)
            n = hay_body.count(t)
            if n:
                score += min(n, 3)
                if t not in hits:
                    hits.append(t)
        # A query naming a canonical section always includes it.
        if s["key"] and any(t in s["key"] or s["key"].startswith(t)
                            for t in terms):
            score += 5
        scored.append({**s, "score": score, "matched_terms": hits})
    ranked = sorted((s for s in scored if s["score"] > 0),
                    key=lambda s: -s["score"])[:max_sections]
    # Present in document order, not score order.
    chosen = [s for s in scored if s in ranked]
    if not chosen:  # fall back to title/preamble + Requires, never empty
        chosen = scored[:2]
    rendered = []
    for s in chosen:
        rendered.append((f"## {s['title']}\n\n{s['body']}" if s["title"]
                         else s["body"]).strip())
    return {
        "query": query,
        "sections": [{"title": s["title"], "key": s["key"],
                      "score": s["score"],
                      "matched_terms": s["matched_terms"],
                      "body": s["body"]} for s in chosen],
        "markdown": "\n\n".join(rendered) + "\n",
        "total_sections": len(scored),
        "returned_sections": len(chosen),
        "limits": "keyword relevance heuristic; returned text is verbatim, "
                  "omitted sections still bind",
    }


def edit_contract(text: str, section: str, new_body: str) -> dict:
    """Replace (or append) one section; re-lint the result."""
    key = _canonical_key(section)
    title = dict(CANONICAL).get(key, section.strip()) if key else section.strip()
    sections = parse_sections(text)
    replaced = False
    out = []
    for s in sections:
        if not replaced and s["title"] and (
                (key and s["key"] == key)
                or s["title"].lower() == title.lower()):
            out.append(f"## {title}\n\n{new_body.strip()}")
            replaced = True
        elif s["title"]:
            out.append(f"{'#' * max(s['level'], 1)} {s['title']}\n\n{s['body']}".strip())
        elif s["body"].strip():
            out.append(s["body"].strip())
    if not replaced:
        out.append(f"## {title}\n\n{new_body.strip()}")
    new_text = "\n\n".join(out) + "\n"
    lint = lint_text(new_text, "edited-contract.md")
    return {
        "section": title, "key": key, "replaced": replaced,
        "created": not replaced, "markdown": new_text,
        "lint": {"ok": lint.get("ok"), "errors": lint.get("errors"),
                 "warnings": lint.get("warnings"),
                 "diagnostics": lint.get("diagnostics", [])},
        "limits": "structured replace + heuristic lint; review the diff "
                  "before committing, weakening is not auto-rejected here",
    }
