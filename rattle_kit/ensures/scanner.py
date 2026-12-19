"""Static scan: which public functions state a contract, and which do not."""

from __future__ import annotations

import ast
import os
import re

CONTRACT_DECORATORS = {"requires", "ensures", "contract"}
SKIP_DIRS = {"__pycache__", ".git", ".venv", "venv", "node_modules", "build", "dist", "tests", "test"}


def _is_test_file(name: str) -> bool:
    return name.startswith("test_") or name.endswith("_test.py") or name == "conftest.py"
_DOC_CLAUSE = re.compile(r"^\s*(requires|ensures)\s*:", re.IGNORECASE | re.MULTILINE)


def _decorator_name(node: ast.expr) -> str:
    target = node.func if isinstance(node, ast.Call) else node
    if isinstance(target, ast.Name):
        return target.id
    if isinstance(target, ast.Attribute):
        return target.attr
    return ""


def _contract_kind(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    if any(_decorator_name(d) in CONTRACT_DECORATORS for d in node.decorator_list):
        return "decorator"
    doc = ast.get_docstring(node) or ""
    clauses = {m.group(1).lower() for m in _DOC_CLAUSE.finditer(doc)}
    if clauses == {"requires", "ensures"}:
        return "docstring"
    if clauses:
        return "partial-docstring"
    return "none"


def scan_file(path: str) -> tuple[list[dict], str | None]:
    """Return (function records, parse error or None) for one file.

    Requires: path names a Python source file
    Ensures: parse failures come back as an error string, never an exception
    """
    try:
        with open(path, encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), filename=path)
    except (OSError, SyntaxError, UnicodeDecodeError) as exc:
        return [], f"{path}: {exc}"

    records: list[dict] = []

    def visit(body, prefix: str) -> None:
        for node in body:
            if isinstance(node, ast.ClassDef):
                visit(node.body, f"{prefix}{node.name}.")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name.startswith("_"):
                    continue
                kind = _contract_kind(node)
                records.append(
                    {
                        "file": path,
                        "name": f"{prefix}{node.name}",
                        "line": node.lineno,
                        "contract": kind,
                        "covered": kind in {"decorator", "docstring"},
                    }
                )
                # Nested functions are implementation detail, not surface.

    visit(tree.body, "")
    return records, None


def scan_path(path: str) -> dict:
    """Scan a file or directory tree and return a coverage report.

    Requires: path exists as a file or directory
    Ensures: coverage is covered/total as a percent, 100.0 when total is 0
    """
    files: list[str] = []
    if os.path.isfile(path):
        files = [path]
    else:
        for root, dirs, names in os.walk(path):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
            files.extend(
                os.path.join(root, n)
                for n in sorted(names)
                if n.endswith(".py") and not _is_test_file(n)
            )

    functions: list[dict] = []
    errors: list[str] = []
    for file in files:
        records, error = scan_file(file)
        functions.extend(records)
        if error:
            errors.append(error)

    total = len(functions)
    covered = sum(1 for f in functions if f["covered"])
    return {
        "path": path,
        "files_scanned": len(files),
        "functions": functions,
        "total": total,
        "covered": covered,
        "uncovered": [f for f in functions if not f["covered"]],
        "coverage": round(100.0 * covered / total, 1) if total else 100.0,
        "errors": errors,
    }
