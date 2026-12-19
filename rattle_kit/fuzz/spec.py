"""Spec loading and validation.

A spec is a small JSON (or TOML) document describing a target
``module:function``, how to generate hostile inputs for it, and the
invariants that must hold. Invariant/requires expressions are Python
expressions evaluated with the argument names (and ``result`` for
invariants) in scope, so a spec is code: only run specs you trust,
exactly like a test file.
"""

import json
import os


class SpecError(Exception):
    """Raised for any unreadable or invalid spec (CLI exit code 2)."""


GENERATOR_TYPES = ("int", "float", "bool", "str", "bytes", "choice", "list")


def _validate_generator(gen, where):
    if not isinstance(gen, dict):
        raise SpecError("%s: generator must be an object" % where)
    kind = gen.get("type")
    if kind not in GENERATOR_TYPES:
        raise SpecError(
            "%s: unknown generator type %r (expected one of %s)"
            % (where, kind, ", ".join(GENERATOR_TYPES))
        )
    if kind in ("int", "float", "str", "bytes", "list"):
        lo = gen.get("min", gen.get("min_len", 0))
        hi = gen.get("max", gen.get("max_len", 0))
        if not isinstance(lo, (int, float)) or not isinstance(hi, (int, float)):
            raise SpecError("%s: min/max must be numbers" % where)
        if lo > hi:
            raise SpecError("%s: min (%r) is greater than max (%r)" % (where, lo, hi))
    if kind == "choice" and not gen.get("values"):
        raise SpecError("%s: choice generator needs a non-empty 'values' list" % where)
    if kind == "list":
        if "of" not in gen:
            raise SpecError("%s: list generator needs an 'of' generator" % where)
        _validate_generator(gen["of"], where + ".of")


def validate_spec(spec):
    """Validate and normalize a spec dict in place; return it."""
    if not isinstance(spec, dict):
        raise SpecError("spec must be a JSON/TOML object")
    target = spec.get("target")
    if not target or not isinstance(target, str) or ":" not in target:
        raise SpecError("spec needs a 'target' of the form 'module:function'")
    module, _, func = target.partition(":")
    if not module or not func:
        raise SpecError("target must be of the form 'module:function', got %r" % target)

    args = spec.get("args")
    if not isinstance(args, list) or not args:
        raise SpecError("spec needs a non-empty 'args' list")
    seen = set()
    for i, arg in enumerate(args):
        if not isinstance(arg, dict) or not arg.get("name"):
            raise SpecError("args[%d] needs a 'name'" % i)
        if arg["name"] in seen:
            raise SpecError("duplicate arg name %r" % arg["name"])
        seen.add(arg["name"])
        _validate_generator(arg, "args[%d] (%s)" % (i, arg["name"]))

    spec.setdefault("name", func.rsplit(".", 1)[-1])
    spec.setdefault("seed", 1234)
    spec.setdefault("cases", 200)
    if not isinstance(spec["seed"], int):
        raise SpecError("'seed' must be an integer")
    if not isinstance(spec["cases"], int) or spec["cases"] < 0:
        raise SpecError("'cases' must be a non-negative integer")

    requires = spec.setdefault("requires", [])
    if not isinstance(requires, list) or not all(isinstance(r, str) for r in requires):
        raise SpecError("'requires' must be a list of expression strings")

    invariants = spec.setdefault("invariants", [])
    if not isinstance(invariants, list):
        raise SpecError("'invariants' must be a list")
    normalized = []
    for i, inv in enumerate(invariants):
        if isinstance(inv, str):
            normalized.append({"name": "invariant_%d" % (i + 1), "expr": inv})
        elif isinstance(inv, dict) and inv.get("expr"):
            normalized.append(
                {"name": inv.get("name") or "invariant_%d" % (i + 1), "expr": inv["expr"]}
            )
        else:
            raise SpecError("invariants[%d] needs an 'expr' string" % i)
    spec["invariants"] = normalized

    allow = spec.setdefault("allow_exceptions", [])
    if not isinstance(allow, list) or not all(isinstance(a, str) for a in allow):
        raise SpecError("'allow_exceptions' must be a list of exception class names")

    explicit = spec.setdefault("explicit_cases", [])
    if not isinstance(explicit, list):
        raise SpecError("'explicit_cases' must be a list of argument objects")
    for i, case in enumerate(explicit):
        if not isinstance(case, dict):
            raise SpecError("explicit_cases[%d] must be an object" % i)
        if set(case) != seen:
            raise SpecError(
                "explicit_cases[%d] keys %s must match arg names %s"
                % (i, sorted(case), sorted(seen))
            )
    if spec["cases"] == 0 and not explicit:
        raise SpecError("spec runs zero cases: set 'cases' or add 'explicit_cases'")
    return spec


def load_spec(path):
    """Load a .json or .toml spec file and return the validated dict."""
    if not os.path.isfile(path):
        raise SpecError("spec file not found: %s" % path)
    try:
        if path.endswith(".toml"):
            try:
                import tomllib
            except ImportError:  # Python < 3.11
                raise SpecError("TOML specs need Python 3.11+ (tomllib); use JSON instead")
            with open(path, "rb") as fh:
                spec = tomllib.load(fh)
        else:
            with open(path, "r", encoding="utf-8") as fh:
                spec = json.load(fh)
    except SpecError:
        raise
    except Exception as exc:
        raise SpecError("could not parse spec %s: %s" % (path, exc))
    return validate_spec(spec)
