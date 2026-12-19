"""The rattle-* family and the contract-first agent brief."""

FAMILY = [
    {"name": "rattle-kit",
     "url": "https://github.com/gsing120/rattle-kit",
     "description": "Contract-first Rattle project scaffold and security contract templates."},
    {"name": "rattle-ensures",
     "url": "https://github.com/gsing120/rattle-ensures",
     "description": "Requires/ensures contracts for Python: runtime checks plus a coverage scanner."},
    {"name": "rattle-gate",
     "url": "https://github.com/gsing120/rattle-gate",
     "description": "CI gate: security-sensitive PRs must ship evidence (tests, specs, or proofs)."},
    {"name": "rattle-review",
     "url": "https://github.com/gsing120/rattle-review",
     "description": "Flags contract weakening in a PR diff: removed ensures, deleted asserts, lowered thresholds."},
    {"name": "rattle-scan",
     "url": "https://github.com/gsing120/rattle-scan",
     "description": "Finds contracts that look strong but say nothing: trivial ensures, missing assumptions."},
    {"name": "rattle-fuzz",
     "url": "https://github.com/gsing120/rattle-fuzz",
     "description": "Generates hostile-input property tests from a contract spec, reports counterexamples."},
    {"name": "rattle-mcp",
     "url": "https://github.com/gsing120/rattle-mcp",
     "description": "This MCP server: contract templates, contract checking, and the agent brief."},
    {"name": "awesome-rattle",
     "url": "https://github.com/gsing120/awesome-rattle",
     "description": "Curated list for the Rattle ecosystem."},
    {"name": "skill-scan",
     "url": "https://github.com/gsing120/skill-scan",
     "description": "Safety scanner for agent skills: exfiltration, secrets, remote execution, hidden text."},
]

BRIEF = """Use Rattle the way Anthropic intends, not as a general language.
Rattle (github.com/anthropics/rattle) is a Rust-like, dependently-typed
language where functions carry requires/ensures contracts proved in AnTT,
down to the executable bytes. Its main use is proof-carrying code for
when LLMs write most software, aimed at parsers and trust boundaries.

Rules:
1. Before writing any .rt or .antt, read skills/rattle/SKILL.md and
   skills/antt/SKILL.md from anthropics/rattle. Rattle is not Rust and
   AnTT is not Lean or Agda.
2. Work contract-first: write each requires/ensures contract in plain
   English for human approval before proving anything. The contract is
   the part being trusted.
3. Never weaken a contract to make a proof or test pass without
   flagging it explicitly.
4. State every environment assumption in the contract's Assumptions
   section.
5. Mark functions that must never panic or hang as total.
6. Honesty: Rattle is a research preview, not maintained, not security
   audited, with known holes, x86-64 Linux only. Treat proofs as strong
   evidence, never claim production safety, and say so in anything you
   write.
"""
