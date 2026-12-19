"""Proof certificates: tamper-evident receipts for contract evidence.

A certificate binds a contract file to the evidence files that back
it (test, fuzz, bench, or proof-checker results) by SHA-256, with
every claim labelled by how it was actually established:

- ``proved``      a proof checker accepted it (evidence must say so)
- ``tested``      tests exercised it
- ``fuzzed``      property/fuzz runs exercised it
- ``benchmarked`` measured, correctness gate first

Honesty rule, enforced here: a claim can only carry a status that
matching evidence backs, and ``proved`` evidence must explicitly
record ``"proof_checked": true``. Tests never upgrade to proof.

The certificate carries a SHA-256 digest over its canonical form.
That is tamper-evidence, not an identity signature: anyone can
recompute a digest, so ``verify`` proves the files match the
certificate, not who issued it. The certificate says so itself.
"""

from __future__ import annotations

import hashlib
import json
import platform
from datetime import datetime, timezone
from pathlib import Path

from . import __version__

SCHEMA = "rattle-kit/certificate"
SCHEMA_VERSION = 1
STATUSES = ("assumed", "tested", "fuzzed", "benchmarked", "proved")
LEVELS = STATUSES  # verification slider, weakest to strongest


class CertifyError(Exception):
    """Bad input: unreadable file, bad evidence, unbacked claim."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _canonical(payload: dict) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()


def _digest(cert: dict) -> str:
    body = {k: v for k, v in cert.items() if k not in ("digest", "signature")}
    return hashlib.sha256(_canonical(body)).hexdigest()


def _evidence_entry(kind: str, path: Path, display: str) -> dict:
    if kind not in STATUSES:
        raise CertifyError(
            f"unknown evidence kind {kind!r}; use one of {', '.join(STATUSES)}"
        )
    if not path.is_file():
        raise CertifyError(f"evidence file not found: {display}")
    entry = {
        "kind": kind,
        "path": display,
        "sha256": sha256_file(path),
        "bytes": path.stat().st_size,
    }
    if kind == "proved":
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise CertifyError(
                f"proved evidence must be JSON recording the proof check: {display} ({exc})"
            ) from exc
        if not (isinstance(data, dict) and data.get("proof_checked") is True):
            raise CertifyError(
                f"{display} does not record \"proof_checked\": true; "
                "refusing to label anything proved on tests alone"
            )
        entry["proof_checked"] = True
        if isinstance(data.get("checker"), str):
            entry["checker"] = data["checker"]
    return entry


def issue_certificate(contract: Path, contract_display: str,
                      evidence: list[tuple[str, Path, str]],
                      claims: list[tuple[str, str]],
                      timestamp: str | None = None) -> dict:
    """Build a certificate dict. Raises CertifyError on bad input.

    evidence: [(kind, path, display_path)]; claims: [(status, text)].
    """
    if not contract.is_file():
        raise CertifyError(f"contract file not found: {contract_display}")
    if not evidence and not all(c[0] == "assumed" for c in claims):
        raise CertifyError(
            "no evidence given; only assumed claims may ride without "
            "evidence, and they must carry a review date in the contract"
        )
    entries = [_evidence_entry(kind, path, display)
               for kind, path, display in evidence]
    by_kind: dict[str, list[str]] = {}
    for entry in entries:
        by_kind.setdefault(entry["kind"], []).append(entry["sha256"])

    if not claims:
        claims = [(kind, f"{kind} evidence attached for this contract")
                  for kind in sorted(by_kind, key=STATUSES.index)]
    claim_list = []
    for status, text in claims:
        if status not in STATUSES:
            raise CertifyError(
                f"unknown claim status {status!r}; use one of {', '.join(STATUSES)}"
            )
        if status == "assumed":
            claim_list.append({"text": text.strip(), "status": status,
                               "evidence_sha256": []})
            continue
        if status not in by_kind:
            raise CertifyError(
                f"claim marked {status!r} but no {status} evidence attached; "
                f"attach --evidence {status}=<file> or lower the claim"
            )
        if not text.strip():
            raise CertifyError("claim text must not be empty")
        claim_list.append({
            "text": text.strip(),
            "status": status,
            "evidence_sha256": sorted(by_kind[status]),
        })

    cert = {
        "schema": SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "issued_at": timestamp or datetime.now(timezone.utc).isoformat(),
        "tool": {
            "name": "rattle-kit",
            "version": __version__,
            "python": platform.python_version(),
        },
        "contract": {
            "path": contract_display,
            "sha256": sha256_file(contract),
            "bytes": contract.stat().st_size,
        },
        "evidence": entries,
        "claims": claim_list,
        "limits": (
            "Statuses say how each claim was established; assumed, tested, fuzzed "
            "and benchmarked are not proved. Rattle is a research preview."
        ),
    }
    digest = _digest(cert)
    cert["digest"] = digest
    cert["signature"] = {
        "algorithm": "sha256-digest-only",
        "value": digest,
        "note": (
            "Tamper-evident structure, not a cryptographic identity "
            "signature. Verify proves files match this certificate, "
            "not who issued it."
        ),
    }
    return cert


def _resolve(display: str, cert_dir: Path, root: Path | None) -> Path | None:
    path = Path(display)
    if path.is_absolute():
        return path if path.is_file() else None
    for base in (root, cert_dir, Path.cwd()):
        if base is not None and (base / path).is_file():
            return base / path
    return None


def verify_certificate(cert_path: Path, root: Path | None = None) -> dict:
    """Recompute every hash; report findings. Never raises on tamper."""
    findings: list[dict] = []

    def fail(code: str, message: str) -> None:
        findings.append({"code": code, "message": message})

    try:
        cert = json.loads(cert_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise CertifyError(f"certificate not found: {cert_path}")
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CertifyError(f"cannot read certificate {cert_path}: {exc}") from exc
    if not isinstance(cert, dict) or cert.get("schema") != SCHEMA:
        raise CertifyError(f"{cert_path} is not a {SCHEMA} certificate")

    if cert.get("digest") != _digest(cert):
        fail("digest-mismatch",
             "certificate contents were modified after issue (digest mismatch)")
    signature = cert.get("signature") or {}
    if signature.get("value") != cert.get("digest"):
        fail("signature-mismatch", "signature value does not match digest")

    cert_dir = cert_path.resolve().parent

    def check_file(entry: dict, label: str) -> Path | None:
        display = entry.get("path", "")
        found = _resolve(display, cert_dir, root)
        if found is None:
            fail("missing-file", f"{label} file missing: {display}")
            return None
        if sha256_file(found) != entry.get("sha256"):
            fail("hash-mismatch", f"{label} file changed since issue: {display}")
        return found

    contract = cert.get("contract") or {}
    check_file(contract, "contract")

    evidence = cert.get("evidence") or []
    kinds_present = set()
    hashes_by_kind: dict[str, set] = {}
    for entry in evidence:
        kind = entry.get("kind")
        kinds_present.add(kind)
        hashes_by_kind.setdefault(kind, set()).add(entry.get("sha256"))
        found = check_file(entry, f"{kind} evidence")
        if kind == "proved" and found is not None:
            try:
                data = json.loads(found.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                data = None
            if not (isinstance(data, dict) and data.get("proof_checked") is True):
                fail("unbacked-proof",
                     f"proved evidence no longer records proof_checked: "
                     f"{entry.get('path')}")

    for claim in cert.get("claims") or []:
        status = claim.get("status")
        if status not in STATUSES:
            fail("bad-status", f"claim has unknown status {status!r}")
        elif status == "assumed":
            pass  # slider bottom: labelled, evidence-free by design
        elif status not in kinds_present:
            fail("unbacked-claim",
                 f"claim marked {status!r} with no {status} evidence: "
                 f"{claim.get('text', '')!r}")
        elif not set(claim.get("evidence_sha256") or []) <= hashes_by_kind.get(status, set()):
            fail("unbacked-claim",
                 f"claim cites evidence hashes not in the certificate: "
                 f"{claim.get('text', '')!r}")

    return {
        "certificate": str(cert_path),
        "ok": not findings,
        "claims": [
            {"text": c.get("text"), "status": c.get("status")}
            for c in cert.get("claims") or []
        ],
        "findings": findings,
    }
