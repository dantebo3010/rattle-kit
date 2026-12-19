"""Spec inference: draft a contract from Python source.

Reads type hints, guards, asserts, raised exceptions and docstrings
(the rattle-migrate logic, vendored in spirit) and drafts a contract
marked INFERRED with explicit holes where the code says nothing.
A draft for human/agent approval, never a proved spec.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path


class InferError(Exception):
    pass


def _unparse(node) -> str:
    try:
        return ast.unparse(node) if node is not None else ""
    except Exception:
        return ""


def _negate(node) -> str:
    text = _unparse(node)
    for op, inv in (("==", "!="), ("!=", "=="), ("<=", ">"),
                    (">=", "<"), ("<", ">="), (">", "<=")):
        if f" {op} " in text:
            return text.replace(f" {op} ", f" {inv} ", 1)
    if text.startswith("not "):
        return text[4:]
    return f"not ({text})"


def _type_clause(subject: str, ann) -> str | None:
    if ann is None:
        return None
    name = _unparse(ann)
    hints = {
        "int": f"`{subject}` is an int within its stated bound",
        "str": f"`{subject}` is a str with a stated maximum length",
        "bytes": f"`{subject}` is bytes with a stated maximum length",
        "float": f"`{subject}` is a finite float (no NaN/inf) unless stated",
        "bool": f"`{subject}` is a bool",
    }
    return hints.get(name, f"`{subject}` has type `{name}`")


def _docstring_parts(doc: str | None):
    if not doc:
        return "", [], []
    summary, returns, raises, mode = "", [], [], None
    for line in doc.splitlines():
        stripped = line.strip()
        low = stripped.lower()
        if low.startswith(("returns:", "return:")):
            mode = "returns"; continue
        if low.startswith(("raises:", "raise:")):
            mode = "raises"; continue
        if mode == "returns" and stripped:
            returns.append(stripped)
        elif mode == "raises" and stripped:
            raises.append(stripped)
        elif not summary and stripped:
            summary = stripped
    return summary, returns, raises


def infer_function(fn, qualname: str) -> dict:
    requires, ensures, evidence = [], [], []
    params = [a for a in fn.args.posonlyargs + fn.args.args
              if a.arg not in ("self", "cls")]
    for p in params:
        clause = _type_clause(p.arg, p.annotation)
        if clause:
            requires.append(clause)
            evidence.append(f"type hint on `{p.arg}`")
    for stmt in fn.body:
        if isinstance(stmt, ast.Assert):
            requires.append(f"`{_unparse(stmt.test)}`")
            evidence.append(f"assert at line {stmt.lineno}")
        elif isinstance(stmt, ast.If) and len(stmt.body) == 1 \
                and isinstance(stmt.body[0], ast.Raise) and not stmt.orelse:
            exc = stmt.body[0].exc
            name = _unparse(exc.func) if isinstance(exc, ast.Call) \
                else _unparse(exc)
            requires.append(f"`{_negate(stmt.test)}`")
            evidence.append(f"guard at line {stmt.lineno} raises {name}")
    summary, doc_returns, doc_raises = _docstring_parts(ast.get_docstring(fn))
    if summary:
        evidence.append("docstring summary")
    ret = _type_clause("result", fn.returns)
    if ret:
        ensures.append(ret); evidence.append("return annotation")
    for line in doc_returns:
        ensures.append(f"per docstring, returns: {line}")
    raised = sorted({_unparse(n.exc.func) if isinstance(n.exc, ast.Call)
                     else _unparse(n.exc)
                     for n in ast.walk(fn)
                     if isinstance(n, ast.Raise) and n.exc is not None} - {""})
    for name in raised:
        ensures.append(f"may raise {name} (state exactly when)")
    for line in doc_raises:
        ensures.append(f"per docstring, raises: {line}")
    holes = []
    if not requires:
        holes.append("Requires: no hint, guard or assert found")
        requires.append("HOLE: state what callers must guarantee")
    if not ensures:
        holes.append("Ensures: no return annotation or docstring found")
        ensures.append("HOLE: state what this function guarantees")
    return {"name": fn.name, "qualname": qualname, "line": fn.lineno,
            "summary": summary, "requires": requires, "ensures": ensures,
            "evidence": evidence or ["signature only"], "holes": holes}


def infer_module(path: Path) -> dict:
    if not path.is_file():
        raise InferError(f"module not found: {path}")
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError as exc:
        raise InferError(f"could not parse {path}: {exc}")
    functions = []

    def walk(node, prefix=""):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if not child.name.startswith("_"):
                    functions.append(infer_function(
                        child, f"{prefix}{child.name}"))
            elif isinstance(child, ast.ClassDef):
                walk(child, f"{prefix}{child.name}.")
    walk(tree)
    lines = [f"# Inferred contract draft: {path.name}", "",
             "INFERRED from type hints, guards, asserts and docstrings. "
             "Approve clause by clause; holes must be filled by a human "
             "or agent who knows the intent. Nothing here is proved.", ""]
    for f in functions:
        lines += [f"## {f['qualname']} (line {f['line']})", ""]
        if f["summary"]:
            lines += [f["summary"], ""]
        lines += ["### Requires", ""] + [f"- {c}" for c in f["requires"]]
        lines += ["", "### Ensures", ""] + [f"- {c}" for c in f["ensures"]]
        lines += ["", "### Failure modes", "",
                  "- HOLE: state rejection behaviour and partial effects",
                  "", "### Assumptions", "",
                  "- INFERRED draft; evidence: " + "; ".join(f["evidence"]),
                  ""]
    return {"module": str(path), "functions": functions,
            "function_count": len(functions),
            "holes": sum(len(f["holes"]) + 1 for f in functions),
            "markdown": "\n".join(lines),
            "limits": "inferred draft from static signals; intent is not "
                      "in the code, holes are explicit"}
