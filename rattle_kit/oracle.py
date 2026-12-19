"""Counterexample oracle + one-call mechanical repair.

Runs boundary probes (and a fuzz spec when given) against a target,
shrinks the first crashing input to a minimal counterexample, and
emits a diff-style repair suggestion. ``repair`` applies only safe
mechanical contract repairs (missing sections, rejection clause,
bounds placeholder) and re-checks. Heuristic probing, not proof:
no counterexample found means none of these probes failed.
"""
from __future__ import annotations

import difflib
import inspect
import re
from pathlib import Path

from .contractlint import lint_text
from .fuzz.engine import import_target
from .fuzz.spec import SpecError, load_spec
from .fuzz.engine import run_spec

SECTIONS = ["Requires", "Ensures", "Failure modes", "Assumptions"]
SECTION_STUBS = {
    "Requires": "- every untrusted input is named with its type and bound before use",
    "Ensures": "- invalid input is rejected with no partial effects (default deny)",
    "Failure modes": "- invalid input is rejected; no state changes on rejection",
    "Assumptions": "- caller environment facts the contract rests on are listed here",
}


class OracleError(Exception):
    pass


def _probes(param):
    ann = param.annotation
    name = param.name.lower()
    if ann is int or "count" in name or "size" in name or "amount" in name or "len" in name:
        return [0, 1, -1, 2, 127, 128, 255, 256, 65535, 2**31 - 1, 2**31, -2**31]
    if ann is bytes or "data" in name or "buf" in name or "payload" in name:
        return [b"", b"\x00", b"a", b"\xff" * 16, b"A" * 1024]
    if ann is float:
        return [0.0, 1.0, -1.0, float("inf"), float("nan")]
    if ann is bool:
        return [True, False]
    return ["", "a", "0", "-1", "x" * 256, None]


def _shrink(value, still_fails):
    """Greedily shrink one argument while the failure persists."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        for cand in (0, 1, -1, 2, -2):
            if abs(cand) < abs(value) and still_fails(cand):
                return cand
        lo, hi = 0, value
        while abs(hi - lo) > 1:
            mid = (lo + hi) // 2
            if still_fails(mid):
                hi = mid
            else:
                lo = mid
        return hi
    if isinstance(value, (bytes, str)):
        cur = value
        while len(cur) > 0 and still_fails(cur[: len(cur) // 2]):
            cur = cur[: len(cur) // 2]
        while len(cur) > 1 and still_fails(cur[:-1]):
            cur = cur[:-1]
        return cur
    return value


def probe_target(target: str) -> dict:
    try:
        func = import_target(target)
    except SpecError as exc:
        raise OracleError(str(exc)) from exc
    params = [p for p in inspect.signature(func).parameters.values()
              if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
    probe_lists = [_probes(p) for p in params]
    cases = []
    if not params:
        cases = [()]
    else:
        base = [lst[0] for lst in probe_lists]
        for i, lst in enumerate(probe_lists):
            for v in lst:
                case = list(base); case[i] = v; cases.append(tuple(case))
    for case in cases:
        try:
            func(*case)
        except Exception as exc:  # noqa: BLE001 - counterexample is the point
            def fails(candidate, idx=None):
                trial = list(case)
                if idx is not None:
                    trial[idx] = candidate
                try:
                    func(*trial)
                    return False
                except Exception:
                    return True
            minimal = list(case)
            for i, v in enumerate(case):
                minimal[i] = _shrink(v, lambda c, i=i: fails(c, i))
            try:
                func(*minimal)
                err = f"{type(exc).__name__}: {exc}"
            except Exception as exc2:
                err = f"{type(exc2).__name__}: {exc2}"
            return {"ok": False, "target": target, "cases_run": len(cases),
                    "counterexample": {
                        "inputs": {p.name: repr(v) for p, v in zip(params, minimal)},
                        "error": err,
                        "minimal": True}}
    return {"ok": True, "target": target, "cases_run": len(cases),
            "counterexample": None}


def repair_suggestions(contract_text: str, probe: dict | None) -> list[dict]:
    out = []
    for section in SECTIONS:
        if not re.search(rf"^#{{1,3}}\s+{re.escape(section)}\b", contract_text, re.M | re.I):
            out.append({"kind": "add-section", "section": section,
                        "diff": f"+## {section}\n+{SECTION_STUBS[section]}"})
    ensures = re.search(r"^##\s+Ensures\b(.*?)(?=^##\s|\Z)", contract_text, re.M | re.S | re.I)
    if ensures and "reject" not in ensures.group(1).lower():
        out.append({"kind": "add-rejection-clause", "section": "Ensures",
                    "diff": "+- invalid input is rejected with no partial effects (default deny)"})
    if probe and not probe["ok"]:
        ce = probe["counterexample"]
        out.append({"kind": "counterexample", "section": "Failure modes",
                    "diff": f"+- input {ce['inputs']} must be rejected, not raise {ce['error']}"})
    return out


def run_oracle(contract: Path, target: str | None = None,
               spec: Path | None = None) -> dict:
    if not contract.is_file():
        raise OracleError(f"contract not found: {contract}")
    text = contract.read_text(encoding="utf-8", errors="replace")
    lint = lint_text(text, contract.name)
    probe = probe_target(target) if target else None
    fuzz = None
    if spec:
        try:
            fuzz = run_spec(load_spec(spec), target=target)
        except SpecError as exc:
            raise OracleError(str(exc)) from exc
    suggestions = repair_suggestions(text, probe)
    ok = lint["ok"] and (probe is None or probe["ok"]) and (fuzz is None or fuzz["ok"])
    return {"ok": ok, "contract": str(contract), "lint": lint,
            "probe": probe, "fuzz": fuzz, "repairs": suggestions,
            "limits": "boundary probes and heuristics; no counterexample "
                      "found is not proof of correctness"}


def repair_contract(contract: Path, apply: bool = False) -> dict:
    if not contract.is_file():
        raise OracleError(f"contract not found: {contract}")
    text = contract.read_text(encoding="utf-8", errors="replace")
    new = text.rstrip("\n") + "\n"
    applied = []
    for section in SECTIONS:
        if not re.search(rf"^#{{1,3}}\s+{re.escape(section)}\b", new, re.M | re.I):
            new += f"\n## {section}\n\n{SECTION_STUBS[section]}\n"
            applied.append(f"add-section:{section}")
    ensures = re.search(r"(^##\s+Ensures\b.*?)(?=^##\s|\Z)", new, re.M | re.S | re.I)
    if ensures and "reject" not in ensures.group(1).lower():
        insert_at = ensures.end(1)
        new = new[:insert_at].rstrip("\n") + \
            "\n- invalid input is rejected with no partial effects (default deny)\n" + \
            new[insert_at:]
        applied.append("add-rejection-clause")
    diff = "\n".join(difflib.unified_diff(
        text.splitlines(), new.splitlines(),
        fromfile=str(contract), tofile=str(contract) + " (repaired)",
        lineterm=""))
    if apply and applied:
        contract.write_text(new, encoding="utf-8")
    recheck = lint_text(new, contract.name)
    return {"ok": recheck["ok"], "contract": str(contract),
            "applied": applied, "diff": diff, "written": bool(apply and applied),
            "recheck": recheck,
            "limits": "mechanical repairs only; stub clauses must be "
                      "replaced with real bounds by a human or agent"}
