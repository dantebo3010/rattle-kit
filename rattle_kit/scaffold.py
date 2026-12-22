"""Project scaffolding for contract-first Rattle work.

The scaffold is deliberately small: an agent brief (AGENTS.md /
CLAUDE.md), folders for specs, proofs and source, the five contract
templates under contracts/, and a README that states the limits
honestly. Nothing here compiles or proves anything; it sets up the
working agreement so a human and an AI agent start in the right
order: contract first, proof second, code third.
"""

from __future__ import annotations

from importlib import resources
from pathlib import Path

TEMPLATE_NAMES = (
    "untrusted-parser",
    "auth-token-check",
    "money-arithmetic",
    "sandbox-permission-check",
    "file-upload",
)

AGENTS_MD = """\
# Working in this repository

This project uses Rattle (https://github.com/anthropics/rattle), a
Rust-like dependently-typed language where functions carry
`requires`/`ensures` contracts that are proved in AnTT, Anthropic's
proof assistant, down to the executable's x86 bytes. The point is
proof-carrying code for security boundaries: the model writes the
code and the proof, a checker that does not trust the model accepts
or rejects it, and the human reviews the contract.

## Read the skills first

Rattle is not Rust and AnTT is not Lean or Agda. Before writing any
`.rt` or `.antt` file, read the official Agent Skills in the Rattle
repository: `skills/rattle/SKILL.md` for Rattle code, contracts and
proofs, then `skills/antt/SKILL.md` for AnTT definitions and proofs.
Copy them into your tool's skills folder. Do not guess syntax from
Rust, Lean, or Agda habits.

## Contract-first workflow

1. Pick the boundary. Start from a template in `contracts/` (untrusted
   parser, auth token check, money arithmetic, sandbox permission
   check, file upload) and adapt it to the real boundary in `specs/`.
2. Write the contract in plain English first: what the caller must
   guarantee (`requires`), what the function promises (`ensures`),
   the failure modes, and every assumption about the environment.
3. Contract approval gate: a human approves the plain-English
   contract before any proof work starts. The contract is the part
   being trusted, so it gets reviewed like a security design, not
   skimmed like a comment.
4. Only then write the Rattle code in `src/` and the AnTT contracts
   and proofs in `specs/` and `proofs/`, following the skills.
5. Mark functions that must never panic or hang as total
   (`#[total]`), and state resource bounds where hostile input can
   drive allocation or recursion.

## Rules that do not bend

- Never weaken a contract to make a proof pass without flagging it
  to the human and getting approval. A weaker contract that proves
  is worse than a strong contract that does not yet.
- List every assumption explicitly, in the contract file, under an
  Assumptions heading. Rattle proofs end at a formal model of x86
  and Linux whose match with real hardware is tested, not proved,
  and nothing checks environment assumptions at run time.
- State failure behaviour in the contract: rejection is a defined
  outcome, panic and hang are contract violations.
- Keep the specification small and obviously correct, and prove the
  fast implementation agrees with it. That is the pattern in
  Anthropic's verified zlib example.
- Run `rattle-kit check .` before calling a contract done. It only
  verifies the scaffold and contract structure; it proves nothing.

## Honest limits

Rattle is a research preview: not maintained, not security audited,
with known holes, x86-64 Linux only, no package registry, and a
compiler that takes hours to build from source. Do not use it for
production, and do not describe anything in this repository as
proved or production-safe unless a proof has actually been checked
by AnTT and the assumptions are stated next to the claim. Even then,
a checked proof is strong evidence, not a guarantee: the frontend
that lowers Rattle source to MIR is trusted, constant-time behaviour
cannot currently be proved, and calls into C take their declared
contract as an axiom.

## Layout

- `contracts/` plain-English contract templates and finished contracts
- `specs/` AnTT specifications: the small, obviously-correct twin
- `proofs/` AnTT proofs that the implementation meets the spec
- `src/` Rattle source (`.rt` files)
"""

CLAUDE_MD = """\
@AGENTS.md

Follow the contract-first workflow in AGENTS.md: read the official
Rattle and AnTT skills before writing any `.rt` or `.antt`, get the
plain-English contract approved before proving anything, never
weaken a contract silently, and list every assumption. Rattle is a
research preview with known holes; never claim code here is proved
or production-safe without a checked proof and stated assumptions.
"""

README_MD = """\
# {name}

A contract-first Rattle project, scaffolded with
[rattle-kit](https://github.com/gsing120/rattle-kit).

[Rattle](https://github.com/anthropics/rattle) is Anthropic's
Rust-like dependently-typed language where functions carry
`requires`/`ensures` contracts proved in AnTT down to the
executable's x86 bytes. This repository is where a human and an AI
agent write the contract for one security boundary, get it approved,
and then work on code and proof against it.

## Start here

1. Read `AGENTS.md`. It is the brief for both humans and agents:
   skills first, contract approval gate, never weaken a contract
   silently, list every assumption.
2. Pick a template in `contracts/` (untrusted parser, auth token
   check, money arithmetic, sandbox permission check) and adapt it
   to your boundary. Keep the Requires, Ensures, and Assumptions
   headings; `rattle-kit check .` verifies they are present.
3. Copy the official skills from the Rattle repository
   (`skills/rattle`, `skills/antt`) into your agent tool's skills
   folder before writing any `.rt` or `.antt`.
4. Build the Rattle compiler from source when you are ready to check
   proofs. Expect that build to take hours.

## Layout

- `contracts/` plain-English contracts, reviewed by a human first
- `specs/` AnTT specifications
- `proofs/` AnTT proofs
- `src/` Rattle source

## Honest limits

Rattle is a research preview: not maintained, not security audited,
known holes, x86-64 Linux only. Nothing in this repository is proved
or production-safe by virtue of being scaffolded here. A contract is
a statement of intent until AnTT has checked a proof of it, and even
a checked proof rests on stated assumptions about the machine, the
kernel, and the trusted frontend. Read Rattle's threat model
(`rattle/docs/THREAT_MODEL.md` in the Rattle repository) before
believing any guarantee.
"""

GITIGNORE = """\
# Rattle / AnTT build output and caches.
# Never share AnTT or Bazel caches with people or jobs you do not
# trust: a check does not defend against forged caches.
build/
bazel-*/
.antt-cache/
__pycache__/
*.pyc
"""


def _template_text(name: str) -> str:
    resource = resources.files("rattle_kit").joinpath("templates", f"{name}.md")
    return resource.read_text(encoding="utf-8")


def scaffold(target: Path, force: bool = False) -> list[Path]:
    """Create the project scaffold under target. Returns created paths.

    Raises FileExistsError if target exists and is non-empty and
    force is False. With force, existing files are overwritten and
    unrelated files are left alone.
    """
    target = Path(target)
    if target.exists() and any(target.iterdir()) and not force:
        raise FileExistsError(
            f"{target} already exists and is not empty; pass --force to scaffold into it"
        )
    created: list[Path] = []

    def write(rel: str, text: str) -> None:
        path = target / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        created.append(path)

    write("AGENTS.md", AGENTS_MD)
    write("CLAUDE.md", CLAUDE_MD)
    write("README.md", README_MD.format(name=target.resolve().name or "rattle-project"))
    write(".gitignore", GITIGNORE)
    for folder in ("specs", "proofs", "src"):
        write(f"{folder}/.gitkeep", "")
    for name in TEMPLATE_NAMES:
        write(f"contracts/{name}.md", _template_text(name))
    return created
