"""Equivalence + strangler migration: differential-test old vs new.

Runs both implementations on boundary + seeded-random inputs derived
from the spec (or the old function's signature), compares results
and exception types, and shrinks the first mismatch to a minimal
counterexample. Output is certificate-ready JSON: feed it to
`certify issue --evidence tested=equiv.json`. Differential testing
is evidence, not an equivalence proof; it says so in the output.
"""
from __future__ import annotations

import hashlib
import inspect
import json
import math
import random
from pathlib import Path

from .fuzz.engine import import_target
from .fuzz.spec import SpecError
from .oracle import _probes, _shrink


class EquivError(Exception):
    pass


def _load_spec(spec_path: Path | None) -> dict:
    if spec_path is None:
        return {}
    try:
        data = json.loads(spec_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise EquivError(f"could not read spec {spec_path}: {exc}")
    if not isinstance(data, dict):
        raise EquivError("spec must be a JSON object")
    return data


def _random_value(rng: random.Random, sample):
    if isinstance(sample, bool):
        return rng.choice([True, False])
    if isinstance(sample, int):
        return rng.choice([0, 1, -1, rng.randint(-1000, 1000),
                           rng.randint(-2**31, 2**31)])
    if isinstance(sample, float):
        return rng.choice([0.0, -0.0, 1.5, -2.25, rng.uniform(-1e6, 1e6)])
    if isinstance(sample, str):
        alphabet = "abcXYZ019 _-./"
        return "".join(rng.choice(alphabet)
                       for _ in range(rng.randint(0, 24)))
    if isinstance(sample, list):
        return [_random_value(rng, sample[0] if sample else 0)
                for _ in range(rng.randint(0, 5))]
    return sample


def _inputs(spec: dict, old_fn, seed: int, rounds: int) -> list[list]:
    cases: list[list] = []
    for case in spec.get("cases", []):
        cases.append(case if isinstance(case, list) else [case])
    params = [p for p in inspect.signature(old_fn).parameters.values()
              if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
    probe_lists = [_probes(p) for p in params] or [[None]]
    # Boundary: vary one argument at a time over its probes.
    base = [pl[0] for pl in probe_lists]
    for i, probes in enumerate(probe_lists):
        for v in probes:
            case = list(base); case[i] = v; cases.append(case)
    rng = random.Random(seed)
    for _ in range(rounds):
        cases.append([_random_value(rng, pl[0]) for pl in probe_lists])
    return cases


def _outcome(fn, args):
    try:
        return ("ok", fn(*[a for a in args]))
    except Exception as exc:  # compare exception type, not message
        return ("raise", type(exc).__name__)


def _equal(a, b) -> bool:
    if a[0] != b[0]:
        return False
    x, y = a[1], b[1]
    if isinstance(x, float) and isinstance(y, float) \
            and math.isnan(x) and math.isnan(y):
        return True
    return x == y


def _jsonable(value):
    if isinstance(value, bytes):
        return {"__bytes__": value.decode("latin-1")}
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return str(value)
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        return repr(value)


def run_equiv(spec_path: Path | None, old: str, new: str,
              seed: int = 42, rounds: int = 200) -> dict:
    spec = _load_spec(spec_path)
    try:
        old_fn, new_fn = import_target(old), import_target(new)
    except SpecError as exc:
        raise EquivError(str(exc))
    cases = _inputs(spec, old_fn, seed, rounds)
    mismatch = None
    for args in cases:
        o, n = _outcome(old_fn, args), _outcome(new_fn, args)
        if not _equal(o, n):
            mismatch = (list(args), o, n)
            break
    result = {
        "old": old, "new": new, "seed": seed,
        "cases_run": len(cases) if mismatch is None
                     else cases.index(mismatch[0]) + 1,
        "equivalent_on_tested_inputs": mismatch is None,
        "spec_sha256": hashlib.sha256(
            spec_path.read_bytes()).hexdigest() if spec_path else None,
        "limits": "differential testing on boundary + seeded-random "
                  "inputs; evidence for certify, not an equivalence proof",
    }
    if mismatch:
        args, o, n = mismatch
        # Shrink each argument while the mismatch persists.
        for i in range(len(args)):
            def still_fails(candidate, i=i, args=args):
                trial = list(args); trial[i] = candidate
                return not _equal(_outcome(old_fn, trial),
                                  _outcome(new_fn, trial))
            if isinstance(args[i], (int, str, bytes)) \
                    and not isinstance(args[i], bool):
                args[i] = _shrink(args[i], still_fails)
        o, n = _outcome(old_fn, args), _outcome(new_fn, args)
        result["counterexample"] = {
            "args": [_jsonable(a) for a in args],
            "old": {"kind": o[0], "value": _jsonable(o[1])},
            "new": {"kind": n[0], "value": _jsonable(n[1])},
        }
    return result
