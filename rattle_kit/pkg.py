"""Local package/lemma registry: content-addressed, offline, deterministic.

A registry is a directory holding ``rattle-registry.json`` plus the
registered files under ``packages/``. Every entry pins name, version,
SHA-256 of the file, and its claims (the Ensures clauses, extracted
verbatim). ``verify`` recomputes hashes and fails on tampering.
This is the seed of the proof-carrying registry: entries say what
they claim, hashes say whether the file still says it. Nothing here
proves a claim; certify binds claims to evidence.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path

REGISTRY_FILE = "rattle-registry.json"
_DATA = Path(__file__).resolve().parent / "data"
SEED_INDEX = _DATA / "registry.json"


class PkgError(Exception):
    pass


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def extract_claims(text: str) -> list[str]:
    """Ensures bullets, verbatim first lines, as the entry's claims."""
    claims: list[str] = []
    in_ensures = False
    for line in text.splitlines():
        heading = re.match(r"^#{1,6}\s+(.+?)\s*$", line)
        if heading:
            in_ensures = heading.group(1).strip().lower() in (
                "ensures", "postconditions", "guarantees")
            continue
        if in_ensures:
            bullet = re.match(r"^\s*[-*]\s+(.*\S)\s*$", line)
            if bullet:
                claims.append(bullet.group(1))
    return claims


def _entry(name: str, version: str, rel_path: str, data: bytes) -> dict:
    return {
        "name": name,
        "version": version,
        "path": rel_path,
        "sha256": _sha256(data),
        "bytes": len(data),
        "claims": extract_claims(data.decode("utf-8", errors="replace")),
    }


def seed_entries() -> list[dict]:
    entries = []
    for file in sorted((_DATA / "templates").glob("*.md")):
        entries.append(_entry(file.stem, "0.1.0",
                              f"templates/{file.name}", file.read_bytes()))
    return entries


def write_seed_index() -> Path:
    index = {"registry": "rattle-kit seed lemma/template library",
             "version": 1, "packages": seed_entries()}
    SEED_INDEX.write_text(json.dumps(index, indent=2, sort_keys=True) + "\n",
                          encoding="utf-8")
    return SEED_INDEX


def load_index(registry: Path | None) -> tuple[Path, dict]:
    """Return (registry_dir, index). Default: shipped seed library."""
    if registry is None:
        if not SEED_INDEX.exists():
            write_seed_index()
        return _DATA, json.loads(SEED_INDEX.read_text(encoding="utf-8"))
    index_path = registry / REGISTRY_FILE if registry.is_dir() else registry
    if not index_path.exists():
        raise PkgError(f"no registry index at {index_path}")
    return index_path.parent, json.loads(index_path.read_text(encoding="utf-8"))


def _save(registry_dir: Path, index: dict) -> None:
    index["packages"] = sorted(
        index["packages"], key=lambda e: (e["name"], e["version"]))
    (registry_dir / REGISTRY_FILE).write_text(
        json.dumps(index, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def init_registry(directory: Path, seed: bool = True) -> dict:
    if (directory / REGISTRY_FILE).exists():
        raise PkgError(f"registry already exists at {directory}")
    (directory / "packages").mkdir(parents=True, exist_ok=True)
    packages = []
    if seed:
        for entry in seed_entries():
            src = _DATA / entry["path"]
            rel = f"packages/{entry['name']}-{entry['version']}.md"
            shutil.copyfile(src, directory / rel)
            packages.append({**entry, "path": rel})
    index = {"registry": "local rattle registry", "version": 1,
             "packages": packages}
    _save(directory, index)
    return {"registry": str(directory), "seeded": len(packages),
            "index": str(directory / REGISTRY_FILE)}


def add_package(registry: Path, source: Path, name: str | None,
                version: str) -> dict:
    registry_dir, index = load_index(registry)
    if registry_dir == _DATA:
        raise PkgError("shipped seed library is read-only; "
                       "run rattle-kit pkg init <dir> first")
    if not source.is_file():
        raise PkgError(f"{source} is not a file")
    name = name or source.stem
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", name):
        raise PkgError(f"invalid package name {name!r}: lowercase slug")
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise PkgError(f"invalid version {version!r}: expected X.Y.Z")
    data = source.read_bytes()
    rel = f"packages/{name}-{version}{source.suffix or '.md'}"
    entry = _entry(name, version, rel, data)
    for existing in index["packages"]:
        if existing["name"] == name and existing["version"] == version:
            if existing["sha256"] == entry["sha256"]:
                return {"added": False, "entry": existing,
                        "note": "already registered, identical hash"}
            raise PkgError(
                f"{name} {version} already registered with a different "
                "hash; bump the version, never rewrite history")
    dest = registry_dir / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    index["packages"].append(entry)
    _save(registry_dir, index)
    return {"added": True, "entry": entry}


def list_packages(registry: Path | None, query: str | None = None) -> dict:
    registry_dir, index = load_index(registry)
    packages = index["packages"]
    if query:
        q = query.lower()
        packages = [p for p in packages
                    if q in p["name"].lower()
                    or any(q in c.lower() for c in p["claims"])]
    return {"registry": str(registry_dir), "count": len(packages),
            "packages": packages}


def verify_registry(registry: Path | None) -> dict:
    registry_dir, index = load_index(registry)
    findings = []
    for entry in index["packages"]:
        file = registry_dir / entry["path"]
        if not file.is_file():
            findings.append({"name": entry["name"], "code": "missing",
                             "message": f"{entry['path']} is missing"})
            continue
        actual = _sha256(file.read_bytes())
        if actual != entry["sha256"]:
            findings.append({
                "name": entry["name"], "code": "hash-mismatch",
                "message": f"{entry['path']} hash {actual[:12]}... "
                           f"!= registered {entry['sha256'][:12]}...; "
                           "file changed after registration"})
    return {"registry": str(registry_dir), "ok": not findings,
            "checked": len(index["packages"]), "findings": findings}
