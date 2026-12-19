"""C-ABI drop-in scaffold generator.

Given a spec JSON naming functions, types, and preconditions, emit:

- ``<name>.h``: C header declaring each function, documenting its
  preconditions, and providing a ``<fn>_preconditions_hold`` guard
  synthesized from the decidable preconditions, so an untrusted C
  caller can be checked at the boundary.
- ``<name>.c``: compilable C11 implementation stub. Every function
  checks its synthesized precondition guard first and, on violation,
  records ``<NAME>_ERR_PRECONDITION`` in a thread-local last-error
  slot and returns the type's error sentinel (negative for signed,
  0 for unsigned/bool, NULL for pointers) without touching outputs.
  Bodies are marked TODO where the verified implementation goes.
- ``<name>_reference.py``: Python reference stub where every
  function checks its preconditions at runtime (raising ValueError)
  before raising NotImplementedError for the body.
- ``README.md``: the drop-in path, honestly labelled scaffold.

This is a scaffold, not a compiled verified binary. Until a Rattle
backend emits C-ABI objects, nothing here is proved or drop-in
ready; the guard and the reference checks are the contract made
executable at the boundary, which is the part agents can use today.

Output is deterministic: same spec, byte-identical files.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

C_TYPES = {
    "bool": "bool",
    "i8": "int8_t", "i16": "int16_t", "i32": "int32_t", "i64": "int64_t",
    "u8": "uint8_t", "u16": "uint16_t", "u32": "uint32_t", "u64": "uint64_t",
    "f32": "float", "f64": "double",
    "usize": "size_t", "isize": "ptrdiff_t",
    "void": "void",
    "bytes": "const uint8_t *",
    "mut_bytes": "uint8_t *",
    "cstr": "const char *",
}
PY_TYPES = {
    "bool": "bool",
    "i8": "int", "i16": "int", "i32": "int", "i64": "int",
    "u8": "int", "u16": "int", "u32": "int", "u64": "int",
    "f32": "float", "f64": "float",
    "usize": "int", "isize": "int",
    "void": "None",
    "bytes": "bytes", "mut_bytes": "bytearray", "cstr": "str",
}
IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class AbiError(Exception):
    """Bad spec: unknown type, bad identifier, unusable precondition."""


def load_spec(path: Path) -> dict:
    try:
        spec = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise AbiError(f"spec not found: {path}")
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AbiError(f"cannot read spec {path}: {exc}") from exc
    validate_spec(spec)
    return spec


def _check_expr(expr: str, params: set[str], where: str) -> None:
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise AbiError(f"{where}: precondition {expr!r} does not parse: {exc}")
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            raise AbiError(
                f"{where}: precondition {expr!r} calls a function; "
                "guards must be decidable comparisons over parameters"
            )
        if isinstance(node, ast.Name) and node.id not in params \
                and node.id not in ("True", "False", "None"):
            raise AbiError(
                f"{where}: precondition {expr!r} names {node.id!r}, "
                "which is not a parameter"
            )


def validate_spec(spec: dict) -> None:
    if not isinstance(spec, dict):
        raise AbiError("spec must be a JSON object")
    name = spec.get("name", "")
    if not IDENT.match(str(name)):
        raise AbiError(f"spec name {name!r} must be a C identifier")
    functions = spec.get("functions")
    if not isinstance(functions, list) or not functions:
        raise AbiError("spec needs a non-empty functions list")
    seen = set()
    for fn in functions:
        fname = fn.get("name", "")
        if not IDENT.match(str(fname)):
            raise AbiError(f"function name {fname!r} must be a C identifier")
        if fname in seen:
            raise AbiError(f"duplicate function {fname!r}")
        seen.add(fname)
        if fn.get("return", "void") not in C_TYPES:
            raise AbiError(
                f"{fname}: unknown return type {fn.get('return')!r}; "
                f"use one of {', '.join(sorted(C_TYPES))}"
            )
        params = fn.get("params", [])
        pnames = set()
        for param in params:
            if not IDENT.match(str(param.get("name", ""))):
                raise AbiError(f"{fname}: bad parameter name {param.get('name')!r}")
            if param["name"] in pnames:
                raise AbiError(f"{fname}: duplicate parameter {param['name']!r}")
            pnames.add(param["name"])
            if param.get("type") not in C_TYPES or param.get("type") == "void":
                raise AbiError(
                    f"{fname}: unknown type {param.get('type')!r} for "
                    f"{param['name']}; use one of "
                    f"{', '.join(sorted(set(C_TYPES) - {'void'}))}"
                )
        for expr in fn.get("preconditions", []):
            _check_expr(str(expr), pnames, fname)


def _c_expr(expr: str) -> str:
    """Translate a decidable Python-style precondition to C."""
    out = expr
    out = re.sub(r"\bis not None\b", "!= NULL", out)
    out = re.sub(r"\bis None\b", "== NULL", out)
    out = re.sub(r"\band\b", "&&", out)
    out = re.sub(r"\bor\b", "||", out)
    out = re.sub(r"\bnot\b", "!", out)
    out = re.sub(r"\bTrue\b", "1", out)
    out = re.sub(r"\bFalse\b", "0", out)
    out = re.sub(r"\bNone\b", "NULL", out)
    return out


def _c_params(fn: dict) -> str:
    if not fn.get("params"):
        return "void"
    parts = []
    for param in fn["params"]:
        ctype = C_TYPES[param["type"]]
        parts.append(f"{ctype}{param['name']}" if ctype.endswith("*")
                     else f"{ctype} {param['name']}")
    return ", ".join(parts)


def render_header(spec: dict) -> str:
    name = spec["name"]
    guard = name.upper() + "_H"
    lines = [
        f"/* {name}.h - generated by rattle-kit abi. Do not edit by hand;",
        " * regenerate from the spec instead.",
        " *",
        " * Scaffold, not a compiled verified binary. The declarations",
        " * and precondition guards are the contract at the C boundary;",
        " * the implementation behind them is not proved by this header.",
        " */",
        f"#ifndef {guard}",
        f"#define {guard}",
        "",
        "#include <stdbool.h>",
        "#include <stddef.h>",
        "#include <stdint.h>",
        "",
        "/* Error codes recorded by the C11 stub in <name>_last_error().",
        " * RATTLE_OK means no precondition failure was recorded. */",
        f"enum {name}_error {{",
        f"    {name.upper()}_OK = 0,",
        f"    {name.upper()}_ERR_PRECONDITION = 1,",
        f"    {name.upper()}_ERR_NOT_IMPLEMENTED = 2",
        "};",
        "",
        f"/* Last error recorded on this thread; {name.upper()}_OK when",
        " * the most recent call passed its precondition guard. */",
        f"int {name}_last_error(void);",
        "",
        "#ifdef __cplusplus",
        'extern "C" {',
        "#endif",
        "",
    ]
    for fn in spec["functions"]:
        pre = [str(p) for p in fn.get("preconditions", [])]
        ensures = [str(e) for e in fn.get("ensures", [])]
        lines.append("/*")
        if fn.get("doc"):
            lines.append(f" * {fn['doc']}")
        for expr in pre:
            lines.append(f" * Requires: {expr}")
        for expr in ensures:
            lines.append(f" * Ensures: {expr}")
        if not pre:
            lines.append(" * Requires: (none stated)")
        lines.append(" */")
        lines.append(f"{C_TYPES[fn.get('return', 'void')]} {fn['name']}({_c_params(fn)});")
        lines.append("")
        lines.append(
            f"/* Boundary guard: 1 when every stated precondition holds. */"
        )
        lines.append(
            f"static inline int {fn['name']}_preconditions_hold({_c_params(fn)}) {{"
        )
        for param in fn.get("params", []):
            if not any(re.search(rf"\b{param['name']}\b", expr) for expr in pre):
                lines.append(f"    (void){param['name']};")
        if pre:
            joined = " && ".join(f"({_c_expr(expr)})" for expr in pre)
            lines.append(f"    return {joined} ? 1 : 0;")
        else:
            lines.append("    return 1;")
        lines.append("}")
        lines.append("")
    lines += [
        "#ifdef __cplusplus",
        "}",
        "#endif",
        "",
        f"#endif /* {guard} */",
        "",
    ]
    return "\n".join(lines)


_ERROR_SENTINEL = {
    "bool": "false",
    "i8": "-1", "i16": "-1", "i32": "-1", "i64": "-1",
    "isize": "-1", "f32": "-1.0f", "f64": "-1.0",
    "u8": "0", "u16": "0", "u32": "0", "u64": "0", "usize": "0",
    "bytes": "NULL", "mut_bytes": "NULL", "cstr": "NULL",
    "void": None,
}


def render_c(spec: dict) -> str:
    """Compilable C11 implementation stub with precondition guards.

    Guard failure records ERR_PRECONDITION and returns the return
    type's error sentinel before any output is touched. Passing the
    guard reaches a TODO body that records ERR_NOT_IMPLEMENTED and
    returns the same sentinel, so the stub can never silently
    pretend to have computed a result.
    """
    name = spec["name"]
    upper = name.upper()
    lines = [
        f"/* {name}.c - generated by rattle-kit abi. C11 stub: guards",
        " * are executable contract checks, bodies are TODO. This is",
        " * not a verified implementation and proves nothing; it is",
        " * the boundary an implementation must satisfy, compilable",
        " * today so callers and CI can link against the real ABI.",
        " */",
        f'#include "{name}.h"',
        "",
        f"static _Thread_local int {name}_error_slot = {upper}_OK;",
        "",
        f"int {name}_last_error(void) {{",
        f"    return {name}_error_slot;",
        "}",
        "",
    ]
    for fn in spec["functions"]:
        ret = fn.get("return", "void")
        sentinel = _ERROR_SENTINEL[ret]
        pre = [str(p) for p in fn.get("preconditions", [])]
        lines.append(f"{C_TYPES[ret]} {fn['name']}({_c_params(fn)}) {{")
        args = ", ".join(p["name"] for p in fn.get("params", []))
        if pre:
            lines.append(
                f"    if (!{fn['name']}_preconditions_hold({args})) {{")
            lines.append(
                f"        {name}_error_slot = {upper}_ERR_PRECONDITION;")
            lines.append(
                f"        return {sentinel};" if sentinel
                else "        return;")
            lines.append("    }")
        else:
            for param in fn.get("params", []):
                lines.append(f"    (void){param['name']};")
        lines.append(
            f"    {name}_error_slot = {upper}_ERR_NOT_IMPLEMENTED;")
        lines.append(
            "    /* TODO: verified implementation goes here; until "
            "then the")
        lines.append(
            "     * sentinel plus last_error says so, never a fake "
            "result. */")
        lines.append(f"    return {sentinel};" if sentinel
                     else "    return;")
        lines.append("}")
        lines.append("")
    return "\n".join(lines)


def render_reference(spec: dict) -> str:
    name = spec["name"]
    lines = [
        f'"""{name} reference stub, generated by rattle-kit abi.',
        "",
        "Every function checks its stated preconditions at runtime,",
        "then raises NotImplementedError: the body is where the",
        "verified implementation goes. Scaffold, not proof.",
        '"""',
        "",
        "",
    ]
    for fn in spec["functions"]:
        params = fn.get("params", [])
        signature = ", ".join(
            f"{p['name']}: {PY_TYPES[p['type']]}" for p in params
        )
        ret = PY_TYPES[fn.get("return", "void")]
        lines.append(f"def {fn['name']}({signature}) -> {ret}:")
        doc = fn.get("doc", "")
        pre = [str(p) for p in fn.get("preconditions", [])]
        ensures = [str(e) for e in fn.get("ensures", [])]
        lines.append('    """' + (doc or fn["name"]) + ".")
        for expr in pre:
            lines.append(f"    Requires: {expr}")
        for expr in ensures:
            lines.append(f"    Ensures: {expr}")
        lines.append('    """')
        for expr in pre:
            lines.append(f"    if not ({expr}):")
            lines.append(
                f"        raise ValueError("
                f"\"{fn['name']}: precondition violated: {expr}\")"
            )
        lines.append(
            f"    raise NotImplementedError("
            f"\"{fn['name']}: verified implementation goes here\")"
        )
        lines.append("")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def render_readme(spec: dict) -> str:
    name = spec["name"]
    fns = "\n".join(f"- `{fn['name']}`" for fn in spec["functions"])
    return f"""# {name} (C-ABI scaffold)

Generated by `rattle-kit abi` from the spec. Functions:

{fns}

## What is here

- `{name}.h`: declarations, documented preconditions, and a
  `<fn>_preconditions_hold` boundary guard per function, synthesized
  from the spec so untrusted C callers can be checked at entry.
- `{name}.c`: compilable C11 implementation stub. Guard failure
  records `{name.upper()}_ERR_PRECONDITION` (read it with
  `{name}_last_error()`) and returns the return type's error
  sentinel (negative signed, 0 unsigned/bool, NULL pointer) before
  touching outputs. Passing the guard reaches a TODO body that
  records `{name.upper()}_ERR_NOT_IMPLEMENTED` and returns the same
  sentinel: the stub never fakes a result. Compile check:
  `cc -std=c11 -Wall -Wextra -Werror -c {name}.c`.
- `{name}_reference.py`: Python reference stub; preconditions are
  checked at runtime, bodies raise `NotImplementedError`.

## The drop-in path, honestly

This is a scaffold, not a compiled verified binary. The end state
is a Rattle implementation proved against these contracts, emitted
as a C-ABI `.a`/`.so` that drops into C, Rust, Python, or Go where
a high-CVE C parser or codec sits today, with a `rattle-kit certify`
certificate binding the contract to its evidence. Until that
backend exists, the guard and the reference checks are the contract
made executable at the boundary, and nothing here is proved.

Rattle is a research preview: not maintained, not security
audited, x86-64 Linux only. Do not ship this as production-safe.
"""


def generate(spec: dict, out_dir: Path, force: bool = False) -> list[Path]:
    validate_spec(spec)
    name = spec["name"]
    files = {
        f"{name}.h": render_header(spec),
        f"{name}.c": render_c(spec),
        f"{name}_reference.py": render_reference(spec),
        "README.md": render_readme(spec),
    }
    existing = [out_dir / f for f in files if (out_dir / f).exists()]
    if existing and not force:
        raise AbiError(
            f"{existing[0]} already exists; pass --force to regenerate"
        )
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for filename, content in files.items():
        path = out_dir / filename
        path.write_text(content, encoding="utf-8")
        written.append(path)
    return written


_C_TO_SPEC = {v: k for k, v in C_TYPES.items()}
_C_TO_SPEC.update({
    "char": "i8", "unsigned char": "u8", "short": "i16",
    "unsigned short": "u16", "int": "i32", "unsigned int": "u32",
    "unsigned": "u32", "long": "i64", "unsigned long": "u64",
    "long long": "i64", "unsigned long long": "u64",
    "size_t": "usize", "ptrdiff_t": "isize", "void": "void",
    "const char *": "cstr", "char *": "mut_bytes",
    "const uint8_t *": "bytes", "uint8_t *": "mut_bytes",
    "const void *": "bytes", "void *": "mut_bytes",
    "uint64_t *": "mut_bytes", "uint32_t *": "mut_bytes",
    "int *": "mut_bytes", "size_t *": "mut_bytes",
    "const uint32_t *": "bytes", "const uint64_t *": "bytes",
})
_DECL = re.compile(
    r"^\s*(?:extern\s+)?(?P<ret>[A-Za-z_][\w\s\*]*?)\s+"
    r"(?P<name>[A-Za-z_]\w*)\s*\((?P<params>[^)]*)\)\s*;", re.M)


def _spec_type(c_type: str) -> str | None:
    norm = " ".join(c_type.replace("*", " *").split())
    return _C_TO_SPEC.get(norm) or _C_TO_SPEC.get(norm.replace(" *", " *"))


def import_header(path: Path) -> dict:
    """Parse C declarations into contract stubs + an abi spec.

    Preconditions are holes to fill, marked TODO, never invented.
    Unknown types are reported, not guessed.
    """
    if not path.is_file():
        raise AbiError(f"header not found: {path}")
    text = re.sub(r"/\*.*?\*/|//[^\n]*", "", path.read_text(
        encoding="utf-8", errors="replace"), flags=re.S)
    functions, skipped = [], []
    for m in _DECL.finditer(text):
        ret_raw = " ".join(m.group("ret").split())
        if ret_raw in ("typedef", "struct", "enum", "union"):
            continue
        ret = _spec_type(ret_raw)
        params, ok = [], True
        raw_params = m.group("params").strip()
        if raw_params and raw_params != "void":
            for i, raw in enumerate(raw_params.split(",")):
                raw = raw.strip()
                pm = re.match(r"^(.*?[\s\*])([A-Za-z_]\w*)$", raw)
                if pm:
                    ptype_raw, pname = pm.group(1), pm.group(2)
                else:
                    ptype_raw, pname = raw, f"arg{i}"
                ptype = _spec_type(ptype_raw)
                if ptype is None or ptype == "void":
                    ok = False
                    skipped.append({"function": m.group("name"),
                                    "reason": f"unknown parameter type {ptype_raw.strip()!r}"})
                    break
                params.append({"name": pname, "type": ptype})
        if ret is None:
            skipped.append({"function": m.group("name"),
                            "reason": f"unknown return type {ret_raw!r}"})
            continue
        if ok:
            functions.append({"name": m.group("name"), "return": ret,
                              "params": params, "preconditions": [],
                              "ensures": []})
    name = re.sub(r"\W", "_", path.stem) or "imported"
    stubs = []
    for fn in functions:
        plist = ", ".join(f"{p['name']}: {p['type']}" for p in fn["params"])
        stubs.append(
            f"# Contract: {fn['name']}({plist}) -> {fn['return']}\n\n"
            "## Requires\n\n"
            "- TODO: precondition for every parameter, with bounds\n\n"
            "## Ensures\n\n"
            "- invalid input is rejected with no partial effects (default deny)\n"
            "- TODO: exact return guarantee\n\n"
            "## Failure modes\n\n"
            "- invalid input is rejected; no state changes on rejection\n\n"
            "## Assumptions\n\n"
            "- imported from C header; caller obeys the C ABI\n")
    return {"ok": bool(functions), "name": name,
            "spec": {"name": name, "functions": functions},
            "stubs": stubs, "skipped": skipped,
            "limits": "declarations parsed textually; preconditions are "
                      "holes to fill, nothing is proved"}
