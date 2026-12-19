"""rattle-gate.toml-lite config loading.

A deliberately tiny format so the tool stays dependency-free on any
Python version. One key per line:

    # comment
    sensitive_patterns = auth, payment, webhook
    evidence_patterns = tests/*, proofs/*, PROOF.md
    ignore_patterns = docs/*, *.md
    min_evidence = 1

Values may also be written TOML-style: key = ["auth", "payment"].
Unknown keys are an error, so typos fail loudly instead of silently
disabling the gate.

Semantics:
- sensitive_patterns replaces the default keyword set. Each pattern is
  a path keyword; it also becomes its own category name. Use
  "category:keyword" to group, e.g. "auth:login, auth:password".
- evidence_patterns replaces the default evidence globs.
- ignore_patterns drops matching changed files before evaluation.
- min_evidence is how many evidence files a sensitive change needs.
"""

from __future__ import annotations

import os

from .gate import Config

KNOWN_KEYS = {"sensitive_patterns", "evidence_patterns", "ignore_patterns", "min_evidence"}


class ConfigError(Exception):
    pass


def _parse_list(value: str) -> list:
    value = value.strip()
    if value.startswith("[") and value.endswith("]"):
        value = value[1:-1]
    items = []
    for raw in value.split(","):
        item = raw.strip().strip('"').strip("'").strip()
        if item:
            items.append(item)
    return items


def parse_config_text(text: str) -> Config:
    config = Config()
    for lineno, line in enumerate(text.splitlines(), start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise ConfigError(f"line {lineno}: expected key = value, got: {line!r}")
        key, _, value = line.partition("=")
        key = key.strip()
        # Strip a trailing comment that is not inside quotes.
        if " #" in value and '"' not in value and "'" not in value:
            value = value.split(" #", 1)[0]
        value = value.strip()
        if key not in KNOWN_KEYS:
            raise ConfigError(
                f"line {lineno}: unknown key {key!r}. Known keys: {sorted(KNOWN_KEYS)}"
            )
        if key == "min_evidence":
            try:
                config.min_evidence = int(value)
            except ValueError:
                raise ConfigError(f"line {lineno}: min_evidence must be an integer")
            if config.min_evidence < 0:
                raise ConfigError(f"line {lineno}: min_evidence must be >= 0")
        elif key == "sensitive_patterns":
            sensitive = {}
            for item in _parse_list(value):
                if ":" in item:
                    category, _, keyword = item.partition(":")
                else:
                    category = keyword = item
                sensitive.setdefault(category.strip().lower(), []).append(
                    keyword.strip().lower()
                )
            config.sensitive = sensitive
        elif key == "evidence_patterns":
            config.evidence_patterns = _parse_list(value)
        elif key == "ignore_patterns":
            config.ignore_patterns = _parse_list(value)
    return config


def load_config(path: str | None = None) -> Config:
    """Load config from path, or ./rattle-gate.toml if present, else defaults."""
    if path is None and os.path.exists("rattle-gate.toml"):
        path = "rattle-gate.toml"
    if path is None:
        return Config()
    try:
        with open(path, encoding="utf-8") as fh:
            return parse_config_text(fh.read())
    except OSError as exc:
        raise ConfigError(f"cannot read config {path}: {exc}")
