"""End-to-end demo: scaffold, check, lint, classify, scan, receipt.

One command proves the installed toolchain works together on a fresh
project, with per-step timing. Structure and heuristics only; a green
demo proves nothing about any contract's truth.
"""
from __future__ import annotations

import tempfile
import time
from pathlib import Path


def run_demo(keep: str | None = None) -> dict:
    from .checker import check
    from .classify import classify_contract
    from .contractlint import lint_path
    from .receipt import build_receipt
    from .scaffold import scaffold
    from .scan.scanner import scan_path

    steps = []

    def step(name, fn):
        start = time.perf_counter()
        result = fn()
        steps.append({"step": name, "seconds": round(time.perf_counter() - start, 4),
                      "result": result})
        return result

    tmp = None
    if keep:
        root = Path(keep)
    else:
        tmp = tempfile.TemporaryDirectory(prefix="rattle-kit-demo-")
        root = Path(tmp.name) / "demo-project"
    try:
        created = step("init", lambda: [str(p) for p in scaffold(root)])
        checked = step("check", lambda: check(root).as_dict())
        linted = step("lint", lambda: lint_path(root / "contracts"))
        first = sorted((root / "contracts").glob("*.md"))[0]
        classified = step("classify", lambda: classify_contract(
            first, cache_dir=root / ".rattle-cache"))
        scanned = step("scan", lambda: scan_path(root / "contracts").to_dict())
        receipt = step("receipt", lambda: build_receipt(root))
        ok = bool(checked.get("ok")) and linted.get("errors", 1) == 0
        return {
            "ok": ok,
            "root": str(root) if keep else None,
            "kept": bool(keep),
            "files_created": len(created),
            "contracts_checked": checked.get("contracts_checked"),
            "lint_errors": linted.get("errors"),
            "lint_warnings": linted.get("warnings"),
            "classified_domain": classified.get("domain"),
            "scan_score": scanned.get("score"),
            "receipt_missing_evidence": receipt.get("missing", []),
            "steps": [{k: s[k] for k in ("step", "seconds")} for s in steps],
            "total_seconds": round(sum(s["seconds"] for s in steps), 4),
            "limits": "Demo checks structure and heuristics on scaffold "
                      "templates. Nothing is proved or production-safe.",
        }
    finally:
        if tmp is not None:
            tmp.cleanup()
