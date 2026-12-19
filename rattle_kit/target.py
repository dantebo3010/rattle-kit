"""Multi-target build plans from an abi spec.

Emits honest per-target plans: what would be built, with which
commands, and the verification status today. Scaffold targets are
labelled scaffold; nothing here claims a verified binary exists
until a Rattle backend emits one.
"""
from __future__ import annotations

from pathlib import Path

from .abi import AbiError, load_spec

TARGETS = {
    "c11": {"triple": "host-c11", "status": "scaffold",
            "commands": ["rattle-kit abi {spec} --out build/c11",
                         "cc -std=c11 -Wall -Wextra -Werror -c build/c11/{name}.c"],
            "note": "header + guards generate today; proof-erased C11 "
                    "backend is the upgrade that makes this verified"},
    "wasm": {"triple": "wasm32-unknown-unknown", "status": "planned",
             "commands": ["rattle-kit abi {spec} --out build/wasm",
                          "clang --target=wasm32 -nostdlib -Wl,--no-entry "
                          "-Wl,--export-all -o build/wasm/{name}.wasm build/wasm/{name}.c"],
             "note": "needs the C11 backend first; plan only, no artifact claimed"},
    "arm64": {"triple": "aarch64-unknown-linux-gnu", "status": "planned",
              "commands": ["rattle-kit abi {spec} --out build/arm64",
                           "aarch64-linux-gnu-gcc -O3 -c build/arm64/{name}.c"],
              "note": "cross-compile plan; verified status waits on backend + bench on hardware"},
    "x86_64": {"triple": "x86_64-unknown-linux-gnu", "status": "scaffold",
               "commands": ["rattle-kit abi {spec} --out build/x86_64",
                            "cc -O3 -march=x86-64-v3 -c build/x86_64/{name}.c",
                            "rattle-kit bench bench.json"],
               "note": "Rattle upstream targets x86-64 Linux; contract and "
                       "bench evidence can attach via certify today"},
}


class TargetError(Exception):
    pass


def build_plans(spec_path: Path, targets: list[str] | None = None) -> dict:
    try:
        spec = load_spec(spec_path)
    except AbiError as exc:
        raise TargetError(str(exc)) from exc
    chosen = targets or list(TARGETS)
    unknown = [t for t in chosen if t not in TARGETS]
    if unknown:
        raise TargetError(
            f"unknown target(s) {', '.join(unknown)}; use {', '.join(TARGETS)}")
    plans = []
    for t in chosen:
        info = TARGETS[t]
        plans.append({
            "target": t, "triple": info["triple"], "status": info["status"],
            "functions": [fn["name"] for fn in spec["functions"]],
            "commands": [c.format(spec=str(spec_path), name=spec["name"])
                         for c in info["commands"]],
            "note": info["note"]})
    return {"ok": True, "name": spec["name"], "plans": plans,
            "limits": "build plans, not built artifacts; status says "
                      "exactly how far each target gets today"}
