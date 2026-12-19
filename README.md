# rattle-kit

Start a contract-first [Rattle](https://github.com/anthropics/rattle)
project in one command, with an agent brief and contract templates
for real security boundaries.

Rattle is Anthropic's Rust-like dependently-typed language where
functions carry `requires`/`ensures` contracts proved in AnTT, its
proof assistant, down to the executable's x86 bytes. The idea is
proof-carrying code for when LLMs write most software: the model
writes the code and the proof, a checker that does not trust the
model accepts or rejects it, and the human reviews the contract.

The hard part for a newcomer is not the syntax. It is knowing how to
start, how to brief an AI agent, and what a good contract for a real
boundary even looks like. That is the gap rattle-kit fills.

## Install

```sh
pip install rattle-kit
```

Or from a clone: `pip install .` Dependency-free Python 3.9+.

## Usage

```sh
rattle-kit init my-parser        # scaffold a project
rattle-kit check my-parser       # verify scaffold + contract structure
rattle-kit check my-parser --json
```

## One toolchain

The whole rattle-* family ships inside rattle-kit as subcommands, so
one install covers the contract-first workflow end to end. Each
subcommand is the standalone tool vendored in, same flags, same exit
codes, no extra dependencies:

```sh
rattle-kit ensures scan src/     # contract coverage for Python today
rattle-kit gate src/auth.py      # sensitive change needs evidence
rattle-kit review --base main    # flag contract weakening in a diff
rattle-kit scan contracts/       # find weak or trivial contracts
rattle-kit bench bench.json      # speed, but only after outputs match
rattle-kit doctor                # is this machine/repo ready?
rattle-kit scene init myscene    # contract-first Blender scene spec
rattle-kit render myscene/scene.json --samples 128 --denoise
```

`bench` compares implementations of the same spec, the way the
verified zlib was compared against libdeflate: a JSON (or TOML)
config names Python functions (`module:function`) or commands with a
`{size}` placeholder, plus input sizes. Every implementation's
output must match the first entry on every size before any timing
is reported; a mismatch fails the run and no speedup is claimed.
Reports median/min time, throughput, and speedup versus the first
entry, with `--json` for CI. Worked example, naive vs optimized
checksum, in `examples/bench/`. Only run configs you trust:
commands execute with your privileges.

`scene` and `render` are the Blender arm: a scene is a contract.
`scene init` scaffolds `scene.json` (objects, materials, lights,
camera, and fine-tuning knobs: resolution, samples, seed, denoising,
Cycles/Eevee engine, colour management) plus `scene-contract.md`
stating what the render must guarantee. `scene check` validates the
spec before render time is spent: sane ranges, seed present, unknown
keys and missing textures flagged. `render` generates a deterministic
Blender Python script (same spec + seed, identical script) and runs
headless Blender if it is on PATH, verifying the PNG dimensions match
the spec; without Blender it writes the script, prints the exact
command, and exits 3. Every knob can be overridden per render
(`--samples`, `--resolution WxH`, `--seed`, `--denoise/--no-denoise`,
`--engine`). Fallen-star example in `examples/scene/`. Honest limits:
the spec is validated, not the image, and Cycles seeded output is not
pixel-identical across Blender versions or hardware.

`doctor` checks the development environment: Python 3.9+, git, gh
installed and authenticated (checked by exit code, account details
never printed), AGENTS.md/CLAUDE.md brief, `contracts/` directory,
CI workflow, sibling rattle tools, and whether the Rattle compiler
is on PATH (usually not, and that is expected; see limits). Each
check is pass/warn/fail with a fix hint; exit 1 only on failures,
`--json` for agents and CI.

Run `rattle-kit <subcommand> --help` for each tool's full options.
The standalone repos (rattle-ensures, rattle-gate, rattle-review,
rattle-scan) remain available if you want just one piece.

`init` creates:

- `AGENTS.md` / `CLAUDE.md`: the contract-first brief. Read the
  official Rattle and AnTT skills first, get the plain-English
  contract approved before proving anything, never weaken a contract
  silently, list every assumption.
- `contracts/`: four templates for real boundaries, each with
  plain-English Requires and Ensures, named failure modes, what a
  proof must cover, and an Assumptions section.
  - untrusted parser (decompression, archives, wire formats)
  - auth token check (signed tokens, API keys, webhook signatures)
  - money arithmetic (splits, fees, rounding, conservation)
  - sandbox permission check (agent tool calls, plugin capabilities)
- `specs/`, `proofs/`, `src/`: where AnTT specifications, AnTT
  proofs, and Rattle source go.
- A README that states the limits honestly.

`check` verifies the scaffold is complete and every contract in
`contracts/` and `specs/` carries non-empty Requires, Ensures, and
Assumptions sections. Exit codes: 0 ok, 1 findings, 2 usage or
unreadable path. `--json` for CI.

## GitHub Action

```yaml
- uses: gsing120/rattle-kit@v1
  with:
    path: .
```

Fails the build if a contract loses its Requires, Ensures, or
Assumptions section. Structural only; see limits below.

## How to work with an AI agent on Rattle

The scaffold's `AGENTS.md` is the brief. The short version:

1. Give the agent the official skills from the Rattle repository
   (`skills/rattle`, `skills/antt`). Rattle is not Rust and AnTT is
   not Lean or Agda; guessing from those habits wastes hours.
2. Contract first, in plain English, approved by a human. The
   contract is the part being trusted.
3. Never let the agent weaken a contract to make a proof pass
   without flagging it. A weaker contract that proves is worse than
   a strong one that does not yet.
4. Every assumption gets listed. Proofs end at a formal model of
   x86 and Linux; nothing checks environment assumptions at run time.

## Honest limits

- Rattle is a research preview: not maintained, not security
  audited, with known holes, x86-64 Linux only, no package registry,
  and a compiler that takes hours to build from source. Anthropic
  says do not use it in production. Read its threat model
  (`rattle/docs/THREAT_MODEL.md`) before believing any guarantee.
- rattle-kit proves nothing. `check` verifies paperwork structure,
  not code. A contract is a statement of intent until AnTT has
  checked a proof of it, and even a checked proof rests on stated
  assumptions: the frontend lowering Rattle to MIR is trusted,
  constant-time behaviour cannot currently be proved, and C calls
  take their declared contract as an axiom.
- Nothing scaffolded by this tool is production-safe, and this
  README will not claim otherwise.

## Sibling tools

- [skill-scan](https://github.com/gsing120/skill-scan): safety scanner for agent skills
- [agentmd-lint](https://github.com/gsing120/agentmd-lint): lint AGENTS.md and CLAUDE.md
- [context-budget](https://github.com/gsing120/context-budget): pack a repo into an agent context under a token budget
- [env-doctor](https://github.com/gsing120/env-doctor): check .env against .env.example, values never printed

## Licence

MIT. Rattle itself is Apache 2.0, copyright Anthropic PBC; this tool
is an independent companion and is not affiliated with Anthropic.

## The rattle-* family

- [rattle-kit](https://github.com/gsing120/rattle-kit): contract-first Rattle project scaffold and templates
- [rattle-ensures](https://github.com/gsing120/rattle-ensures): requires/ensures contracts for Python today
- [rattle-gate](https://github.com/gsing120/rattle-gate): CI gate for security-sensitive PRs
- [skill-scan](https://github.com/gsing120/skill-scan): safety scanner for agent skills
