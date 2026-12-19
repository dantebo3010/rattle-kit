"""The fuzz engine: run a spec against its target, collect counterexamples."""

import importlib
import os
import random
import sys

from .generators import decode_value, encode_value, generate_args
from .spec import SpecError

HELPERS = {
    "abs": abs,
    "all": all,
    "any": any,
    "bool": bool,
    "bytes": bytes,
    "dict": dict,
    "float": float,
    "int": int,
    "isinstance": isinstance,
    "len": len,
    "list": list,
    "max": max,
    "min": min,
    "set": set,
    "sorted": sorted,
    "str": str,
    "sum": sum,
    "tuple": tuple,
}


def import_target(target):
    module_name, _, func_path = target.partition(":")
    if os.getcwd() not in sys.path:
        sys.path.insert(0, os.getcwd())
    try:
        obj = importlib.import_module(module_name)
    except Exception as exc:
        raise SpecError("could not import module %r: %s" % (module_name, exc))
    for part in func_path.split("."):
        if not hasattr(obj, part):
            raise SpecError("target %r has no attribute %r" % (target, part))
        obj = getattr(obj, part)
    if not callable(obj):
        raise SpecError("target %r is not callable" % target)
    return obj


def _evaluate(expr, namespace):
    # One merged scope so comprehensions in invariants can see helpers,
    # argument names and result alike. Spec is trusted code, like a test.
    scope = {"__builtins__": {}}
    scope.update(HELPERS)
    scope.update(namespace)
    return eval(expr, scope, scope)


def _is_allowed(exc, allow_exceptions):
    names = {cls.__name__ for cls in type(exc).__mro__}
    return bool(names.intersection(allow_exceptions))


def run_spec(spec, target=None, seed=None, cases=None, max_failures=1):
    """Run a validated spec. Returns a JSON-serializable result dict."""
    target = target or spec["target"]
    seed = spec["seed"] if seed is None else seed
    cases = spec["cases"] if cases is None else cases
    func = import_target(target)
    arg_names = [a["name"] for a in spec["args"]]
    rng = random.Random(seed)

    explicit = [
        {k: decode_value(v) for k, v in case.items()} for case in spec["explicit_cases"]
    ]
    generated = [generate_args(rng, spec["args"]) for _ in range(cases)]
    all_cases = explicit + generated

    failures = []
    cases_run = 0
    skipped = 0
    for index, inputs in enumerate(all_cases):
        try:
            if not all(_evaluate(req, inputs) for req in spec["requires"]):
                skipped += 1
                continue
        except Exception as exc:
            failures.append(
                _failure(index, inputs, "requires", "requires expression raised: %r" % exc)
            )
            if len(failures) >= max_failures:
                break
            continue
        cases_run += 1
        try:
            result = func(*[inputs[name] for name in arg_names])
        except Exception as exc:
            if _is_allowed(exc, spec["allow_exceptions"]):
                continue
            failures.append(
                _failure(
                    index,
                    inputs,
                    "no_unexpected_exception",
                    "raised %s: %s" % (type(exc).__name__, exc),
                )
            )
            if len(failures) >= max_failures:
                break
            continue
        namespace = dict(inputs)
        namespace["result"] = result
        for invariant in spec["invariants"]:
            try:
                holds = _evaluate(invariant["expr"], namespace)
            except Exception as exc:
                failures.append(
                    _failure(
                        index,
                        inputs,
                        invariant["name"],
                        "invariant expression raised: %r (result=%r)" % (exc, result),
                    )
                )
                break
            if not holds:
                failures.append(
                    _failure(
                        index,
                        inputs,
                        invariant["name"],
                        "invariant %r failed: %s (result=%r)"
                        % (invariant["name"], invariant["expr"], result),
                    )
                )
                break
        if len(failures) >= max_failures:
            break

    vacuous = cases_run == 0 and not failures
    if vacuous:
        failures.append(
            {
                "case_index": None,
                "inputs": {},
                "invariant": "non_vacuous",
                "message": "no case satisfied 'requires'; the contract was never tested",
            }
        )
    return {
        "ok": not failures,
        "status": "pass" if not failures else ("vacuous" if vacuous else "counterexample"),
        "name": spec["name"],
        "target": target,
        "seed": seed,
        "cases_requested": len(all_cases),
        "cases_run": cases_run,
        "skipped_by_requires": skipped,
        "failures": failures,
    }


def _failure(index, inputs, invariant, message):
    return {
        "case_index": index,
        "inputs": {k: encode_value(v) for k, v in inputs.items()},
        "inputs_repr": {k: repr(v) for k, v in inputs.items()},
        "invariant": invariant,
        "message": message,
    }
