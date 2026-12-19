"""FailurePacket: one machine-readable failure schema for every tool.

Harnesses asked for structured counterexamples, not error walls:
every failure an agent must repair should arrive as the same JSON
object whether it came from ``oracle``, ``fuzz``, ``equiv``, or
``gate``. A packet names the obligation that failed, the clause or
rule violated, a minimal witness when one exists, and a concrete
repair hint. Packets are evidence about a failure; they prove
nothing about correctness, and a tool emitting no packet has only
shown its checks passed, never that the code is right.

Schema ``rattle-failure-packet/1`` fields:

- ``schema``: always ``rattle-failure-packet/1``
- ``tool``: emitting tool (``oracle``/``fuzz``/``equiv``/``gate``)
- ``kind``: failure kind within the tool
- ``severity``: ``error`` or ``warning``
- ``message``: one-line human summary
- ``obligation``: what had to hold (contract, invariant, evidence)
- ``clause``: violated clause/rule/code, or null
- ``witness``: minimal counterexample inputs, or null
- ``repair_hint``: concrete next action for an agent
- ``context``: tool-specific facts (target, seed, paths, ...)
"""
from __future__ import annotations

import hashlib
import json

SCHEMA = "rattle-failure-packet/1"
LIMITS = ("failure packets structure a failure for repair; they are "
          "evidence a check failed, never proof anything is correct")

_FIELDS = ("schema", "tool", "kind", "severity", "message",
           "obligation", "clause", "witness", "repair_hint", "context")


def make_packet(tool: str, kind: str, message: str,
                obligation: str | None = None,
                clause: str | None = None,
                witness=None, repair_hint: str = "",
                severity: str = "error",
                context: dict | None = None) -> dict:
    if severity not in ("error", "warning"):
        raise ValueError(f"severity must be error|warning, got {severity!r}")
    return {
        "schema": SCHEMA,
        "tool": tool,
        "kind": kind,
        "severity": severity,
        "message": message,
        "obligation": obligation,
        "clause": clause,
        "witness": witness,
        "repair_hint": repair_hint,
        "context": context or {},
    }


def validate_packet(packet) -> list[str]:
    """Return schema problems; empty means a valid packet."""
    if not isinstance(packet, dict):
        return ["packet is not a JSON object"]
    problems = [f"missing field {f}" for f in _FIELDS if f not in packet]
    if problems:
        return problems
    if packet["schema"] != SCHEMA:
        problems.append(f"schema must be {SCHEMA}")
    for field in ("tool", "kind", "message"):
        if not isinstance(packet[field], str) or not packet[field]:
            problems.append(f"{field} must be a non-empty string")
    if packet["severity"] not in ("error", "warning"):
        problems.append("severity must be error|warning")
    if not isinstance(packet["context"], dict):
        problems.append("context must be an object")
    try:
        json.dumps(packet)
    except (TypeError, ValueError) as exc:
        problems.append(f"packet is not JSON-serializable: {exc}")
    return problems


def packet_id(packet: dict) -> str:
    """Content address: SHA-256 of the canonical packet JSON."""
    canonical = json.dumps(packet, sort_keys=True,
                           separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def packet_envelope(tool: str, ok: bool, packets: list[dict]) -> dict:
    """The ``--packet`` output shape shared by all four tools."""
    for packet in packets:
        problems = validate_packet(packet)
        if problems:  # pragma: no cover - construction guarantees this
            raise ValueError(f"invalid packet from {tool}: {problems}")
    return {
        "ok": ok,
        "tool": tool,
        "packet_schema": SCHEMA,
        "failure_packets": packets,
        "packet_ids": [packet_id(p) for p in packets],
        "limits": LIMITS,
    }


# ------------------------------------------------------------ adapters

def packets_from_oracle(report: dict) -> list[dict]:
    packets = []
    contract = report.get("contract")
    probe = report.get("probe")
    if probe and not probe.get("ok") and probe.get("counterexample"):
        ce = probe["counterexample"]
        packets.append(make_packet(
            "oracle", "counterexample",
            f"target raised on minimal input: {ce.get('error')}",
            obligation=f"contract {contract} holds for target "
                       f"{probe.get('target')}",
            clause="Failure modes",
            witness={"inputs": ce.get("inputs"),
                     "error": ce.get("error"),
                     "minimal": ce.get("minimal", False)},
            repair_hint="reject this input class in Requires/Failure "
                        "modes, or fix the target so it rejects "
                        "cleanly with no partial effects; then rerun "
                        "oracle",
            context={"contract": contract,
                     "target": probe.get("target"),
                     "cases_run": probe.get("cases_run")}))
    lint = report.get("lint") or {}
    for diag in lint.get("diagnostics", []):
        if diag.get("severity") == "error":
            packets.append(make_packet(
                "oracle", "contract-lint",
                diag.get("message", "contract lint error"),
                obligation=f"contract {contract} is complete enough "
                           "to review",
                clause=diag.get("code"),
                witness={"line": diag.get("line")},
                repair_hint=diag.get("fix", "fix the contract clause"),
                context={"contract": contract,
                         "rule": diag.get("rule")}))
    fuzz = report.get("fuzz")
    if fuzz:
        packets += packets_from_fuzz(fuzz)
    return packets


def packets_from_fuzz(result: dict) -> list[dict]:
    packets = []
    for failure in result.get("failures", []):
        invariant = failure.get("invariant")
        packets.append(make_packet(
            "fuzz",
            "vacuous" if invariant == "non_vacuous" else "counterexample",
            failure.get("message", "fuzz failure"),
            obligation=f"invariant {invariant} holds for "
                       f"{result.get('target')}",
            clause=invariant,
            witness={"inputs": failure.get("inputs"),
                     "inputs_repr": failure.get("inputs_repr"),
                     "case_index": failure.get("case_index")},
            repair_hint="fix the target or tighten Requires so this "
                        "input class is rejected; keep the witness "
                        "as a regression case; rerun fuzz with the "
                        "same seed",
            context={"spec": result.get("name"),
                     "target": result.get("target"),
                     "seed": result.get("seed"),
                     "cases_run": result.get("cases_run")}))
    return packets


def packets_from_equiv(report: dict) -> list[dict]:
    if report.get("equivalent_on_tested_inputs"):
        return []
    ce = report.get("counterexample") or {}
    return [make_packet(
        "equiv", "mismatch",
        "old and new implementations disagree on a minimal input",
        obligation=f"{report.get('new')} matches {report.get('old')} "
                   "on every input",
        clause="equivalence",
        witness={"args": ce.get("args"), "old": ce.get("old"),
                 "new": ce.get("new")},
        repair_hint="fix the new implementation (or document an "
                    "intended behaviour change in the contract); "
                    "rerun equiv with the same seed",
        context={"old": report.get("old"), "new": report.get("new"),
                 "seed": report.get("seed"),
                 "cases_run": report.get("cases_run"),
                 "spec_sha256": report.get("spec_sha256")})]


def packets_from_gate(report: dict) -> list[dict]:
    if report.get("passed"):
        return []
    packets = []
    for sensitive in report.get("sensitive", []):
        packets.append(make_packet(
            "gate", "missing-evidence",
            f"sensitive file changed without evidence: "
            f"{sensitive.get('path')}",
            obligation="security-sensitive changes carry evidence "
                       "(tests, spec, proof, contract, PROOF.md)",
            clause=",".join(sensitive.get("categories", [])) or None,
            witness={"path": sensitive.get("path"),
                     "categories": sensitive.get("categories")},
            repair_hint="add evidence in the same change: tests "
                        "covering it, a spec/contract, or a PROOF.md "
                        "note; then rerun gate",
            context={"evidence_present": report.get("evidence", []),
                     "changed_count": report.get("changed_count")}))
    if not packets:  # failed for a reason with no sensitive list
        packets.append(make_packet(
            "gate", "gate-failed",
            report.get("message", "gate failed"),
            obligation="gate passes",
            repair_hint="read the gate message, add the missing "
                        "evidence, rerun gate",
            context={"evidence_present": report.get("evidence", [])}))
    return packets
