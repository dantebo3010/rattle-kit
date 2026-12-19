# Changelog

## 0.19.0 (2026-12-19)

- `rattle-kit demo`: end-to-end smoke in one command. Scaffolds a
  fresh project in a temp directory, then runs check, lint,
  classify, scan, and receipt with per-step timing. `--json` for
  agents and CI, `--keep DIR` to keep the project. Green means
  structure and heuristics pass on templates; nothing is proved.
- Install docs corrected: rattle-kit is not on PyPI yet. README,
  `toolchain install --dry-run`, and the VS Code scaffold now say
  `pip install git+https://github.com/gsing120/rattle-kit`.
- Speed: lazy CLI imports (startup about 96 ms to 70 ms median on
  the build machine); `doctor` git/gh probes run concurrently with
  a 5 s timeout (about 727 ms to 686 ms median; `gh auth status`
  dominates).
- 225 tests.

## 0.18.0 (2026-12-19)

- MCP async swarm tasks with lease check, C11 implementation stub,
  registry prep (pyproject metadata, MANIFEST.in, verified local
  sdist and wheel). Nothing published to PyPI.
- 220 tests.
