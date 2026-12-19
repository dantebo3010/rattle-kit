"""Generate a standalone pytest-style test file from a spec.

The generated file embeds the spec and a small runtime; it does not
import rattle_fuzz, so it can be committed to any repo and run with
pytest or plain ``python test_file.py``.
"""

import re

RUNTIME = r'''
import importlib
import os
import random
import string
import sys

_ALPHABETS = {
    "ascii": string.ascii_letters + string.digits,
    "alpha": string.ascii_letters,
    "digits": string.digits,
    "hex": "0123456789abcdef",
    "printable": string.printable.strip(),
    "text": string.ascii_letters + string.digits + " _-.,:;=/\n\t",
}
_HELPERS = {
    "abs": abs, "all": all, "any": any, "bool": bool, "bytes": bytes,
    "dict": dict, "float": float, "int": int, "isinstance": isinstance,
    "len": len, "list": list, "max": max, "min": min, "set": set,
    "sorted": sorted, "str": str, "sum": sum, "tuple": tuple,
}


def _decode(value):
    if isinstance(value, dict):
        if set(value) == {"__bytes_hex__"}:
            return bytes.fromhex(value["__bytes_hex__"])
        return {k: _decode(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_decode(v) for v in value]
    return value


def _edge(rng, edges):
    return rng.choice(edges) if edges and rng.random() < 0.3 else None


def _length(rng, gen, default_max=32):
    lo, hi = int(gen.get("min_len", 0)), int(gen.get("max_len", default_max))
    edge = _edge(rng, [lo, hi, min(hi, lo + 1), max(lo, hi - 1)])
    return edge if edge is not None else rng.randint(lo, hi)


def _generate(rng, gen):
    kind = gen["type"]
    if kind == "int":
        lo, hi = int(gen.get("min", -1000)), int(gen.get("max", 1000))
        edge = _edge(rng, [v for v in (lo, hi, 0, -1, 1, lo + 1, hi - 1) if lo <= v <= hi])
        return edge if edge is not None else rng.randint(lo, hi)
    if kind == "float":
        lo, hi = float(gen.get("min", -1000.0)), float(gen.get("max", 1000.0))
        edge = _edge(rng, [v for v in (lo, hi, 0.0, -0.0, 1.0, -1.0) if lo <= v <= hi])
        return edge if edge is not None else rng.uniform(lo, hi)
    if kind == "bool":
        return rng.random() < 0.5
    if kind == "str":
        alphabet = _ALPHABETS.get(gen.get("alphabet", "text"), gen.get("alphabet", "text"))
        return "".join(rng.choice(alphabet) for _ in range(_length(rng, gen)))
    if kind == "bytes":
        n = _length(rng, gen, 64)
        edge = _edge(rng, [b"", b"\x00", b"\xff", b"\x00" * max(n, 1)])
        if edge is not None and len(edge) <= int(gen.get("max_len", 64)):
            return edge
        return rng.randbytes(n)
    if kind == "choice":
        return _decode(rng.choice(gen["values"]))
    if kind == "list":
        return [_generate(rng, gen["of"]) for _ in range(_length(rng, gen, 8))]
    raise ValueError("unknown generator type %r" % kind)


def _evaluate(expr, namespace):
    scope = {"__builtins__": {}}
    scope.update(_HELPERS)
    scope.update(namespace)
    return eval(expr, scope, scope)


def _run(spec):
    module_name, _, func_path = spec["target"].partition(":")
    if os.getcwd() not in sys.path:
        sys.path.insert(0, os.getcwd())
    func = importlib.import_module(module_name)
    for part in func_path.split("."):
        func = getattr(func, part)
    arg_names = [a["name"] for a in spec["args"]]
    rng = random.Random(spec["seed"])
    cases = [{k: _decode(v) for k, v in c.items()} for c in spec["explicit_cases"]]
    cases += [
        {a["name"]: _generate(rng, a) for a in spec["args"]}
        for _ in range(spec["cases"])
    ]
    run = 0
    for index, inputs in enumerate(cases):
        if not all(_evaluate(req, inputs) for req in spec["requires"]):
            continue
        run += 1
        try:
            result = func(*[inputs[name] for name in arg_names])
        except Exception as exc:
            allowed = {cls.__name__ for cls in type(exc).__mro__}
            assert allowed.intersection(spec["allow_exceptions"]), (
                "counterexample at case %d (seed %d): inputs=%r raised %s: %s"
                % (index, spec["seed"], inputs, type(exc).__name__, exc)
            )
            continue
        namespace = dict(inputs)
        namespace["result"] = result
        for invariant in spec["invariants"]:
            assert _evaluate(invariant["expr"], namespace), (
                "counterexample at case %d (seed %d): inputs=%r result=%r "
                "violates invariant %r: %s"
                % (index, spec["seed"], inputs, result,
                   invariant["name"], invariant["expr"])
            )
    assert run > 0, "vacuous spec: no case satisfied 'requires'"
    return run
'''


def test_name(spec):
    slug = re.sub(r"[^0-9a-zA-Z_]+", "_", spec["name"]).strip("_") or "contract"
    return "test_rattle_fuzz_%s" % slug


def generate_test(spec, target=None, seed=None, cases=None):
    """Return the source of a standalone test file for a validated spec."""
    effective = dict(spec)
    if target:
        effective["target"] = target
    if seed is not None:
        effective["seed"] = seed
    if cases is not None:
        effective["cases"] = cases
    name = test_name(effective)
    header = (
        '"""Generated by rattle-fuzz from a contract spec. Do not edit by hand;\n'
        "regenerate with: rattle-fuzz gen <spec> -o <this file>\n\n"
        "Target: %s   Seed: %d   Cases: %d (+ %d explicit)\n"
        "Fuzzing samples inputs; it does not prove the contract. A proof\n"
        "(the Rattle endgame) covers every input.\n"
        '"""\n' % (effective["target"], effective["seed"], effective["cases"],
                   len(effective["explicit_cases"]))
    )
    body = "\nSPEC = %r\n" % (effective,)
    test = (
        "\n\ndef %s():\n"
        "    _run(SPEC)\n"
        "\n\nif __name__ == \"__main__\":\n"
        "    print(\"PASS: %%d cases\" %% _run(SPEC))\n" % name
    )
    return header + RUNTIME + body + test
