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

Not on PyPI yet (publishing is a separate, explicit step). Install
from GitHub, or from a clone:

```sh
pip install git+https://github.com/gsing120/rattle-kit
# or: git clone https://github.com/gsing120/rattle-kit && pip install ./rattle-kit
rattle-kit demo --json   # end-to-end smoke: init/check/lint/classify/scan/receipt
```

Dependency-free Python 3.9+.

## Usage

```sh
rattle-kit demo                  # prove the toolchain works end to end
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
rattle-kit fuzz run spec.json    # falsify the contract before proving it
rattle-kit toolchain check       # platform, tools, exact fix commands
rattle-kit toolchain install --dry-run   # pinned install plan, no downloads
rattle-kit certify issue contract.md --evidence tested=results.json --output cert.json
rattle-kit certify verify cert.json      # recompute hashes, fail on tampering
rattle-kit abi spec.json --out dropin/   # C-ABI scaffold: header, C11 stub, guards, reference
rattle-kit mcp                           # MCP server for coding agents (stdio)
rattle-kit fmt contracts/                # canonical contract layout, idempotent
rattle-kit fmt contracts/ --check        # exit 1 + diff summary if not canonical
rattle-kit lint contracts/               # diagnostics with agent-applicable fixes
rattle-kit pkg list                      # shipped seed lemma/template library
rattle-kit pkg init registry/            # local registry, seeded, hash-pinned
rattle-kit pkg verify --registry registry/  # recompute hashes, fail on tampering
rattle-kit lsp                           # language server for contract markdown (stdio)
rattle-kit conformance                   # spec-by-tests corpus, pass/fail per case
rattle-kit playground                    # offline contract playground page (playground.html)
rattle-kit classify contract contracts/parser.md --json  # domain, risk, difficulty, tools
rattle-kit classify diff --base main --json              # sensitivity + required evidence
rattle-kit classify route "format contracts and lint" --json  # cheapest sufficient tier
rattle-kit gate --base main --classify --json            # gate plus classification
rattle-kit lint contracts/ --classify --json             # lint plus classification
rattle-kit lemma graph --json                            # seed library dependency graph
rattle-kit lemma graph contracts/ --json                 # nodes, edges, order, missing, cycles
rattle-kit lemma suggest contracts/auth.md --json        # seed lemmas worth depending on
rattle-kit lemma check contracts/auth.md --json          # missing constant-time / effects gaps
rattle-kit lemma query "compare webhook signature secret" --json  # lemma by goal + dependency closure
rattle-kit keyring init --json                           # encrypted vault (passphrase from env)
rattle-kit keyring serve                                 # org.freedesktop.secrets daemon
rattle-kit oracle contracts/parser.md --target parser:decode --json  # minimal counterexample + repair diff
rattle-kit oracle repair contracts/parser.md --apply     # safe mechanical repairs, re-checked
rattle-kit hole contracts/ --json                        # typed holes, classified, ranked fillings
rattle-kit hole fill contracts/ --apply                  # fill mechanical holes only
rattle-kit abi import include/varint.h --out contracts/  # C header -> contract stubs + spec
rattle-kit assumed . --json                              # @assumed slider, fails if expired/undated
rattle-kit target spec.json --json                       # c11/wasm/arm64/x86_64 build plans, honest status
rattle-kit equiv --old old:fn --new new:fn --json        # differential test, minimal counterexample
rattle-kit receipt . --json                              # trust receipt: contracts/lint/certs/assumed/bench
rattle-kit receipt . --sign --signed-output signed.json --json  # HMAC-sign with vault-held key
rattle-kit receipt --verify-signed signed.json --json    # verify signature, fail if altered
rattle-kit gate src/auth.py --packet                     # FailurePacket JSON, one schema everywhere
rattle-kit swarm lease issue --scope fs:read:contracts/* --subject w1 --json  # capability lease token
rattle-kit infer src/mod.py --json                       # inferred contract draft, holes marked
```

Top-60% optimistic plan, shipped in v0.14.0: counterexample oracle
with shrinking and one-call mechanical repair, typed holes with
ranked candidates, `abi import` turning C headers into contract
stubs (preconditions are TODO holes, never invented), the
verification slider (`assumed < tested < fuzzed < proved`) with
`@assumed(review-by: YYYY-MM-DD)` expiry enforced in CI and in
certify, Secret/effects lint rules RK015-RK018 (secrets never
logged/returned, constant-time comparison, declared bounded
effects), and multi-target build plans labelled scaffold vs
planned. Probing and lint are heuristics; no counterexample found
is not proof, and no target plan is a built artifact.

Optimistic plan items 7-10 plus magic, shipped in v0.15.0:
semantic slicing and structured editing over MCP (`slice_contract`
returns only the sections relevant to a query, verbatim with scores;
`edit_contract` replaces one named section and re-lints, both
protocol versions), `equiv` differential-testing old vs new
implementations on boundary + seeded-random inputs with a shrunk
minimal counterexample and certificate-ready JSON (evidence for
certify, not an equivalence proof), `receipt` aggregating contracts
with hashes, lint, certificates, @assumed markers and bench configs
into a one-page trust receipt that lists missing evidence instead of
omitting it, and `infer` drafting contracts from type hints, guards,
asserts and docstrings, marked INFERRED with explicit holes where
the code says nothing.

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

`fuzz` is falsify-before-prove: property/fuzz tests generated from a
contract spec (JSON or TOML), run with a fixed seed, exact
counterexample inputs when an invariant breaks. `fuzz gen` writes a
standalone test file that imports nothing from rattle-kit. Examples
(money conservation, token-expiry boundary, parser never crashes) in
`examples/fuzz/`. Run it before proof search: an agent proving a
false contract burns tokens for nothing.

`toolchain check` reports platform, arch, Python, git, gh (auth by
exit code only), Blender, and Rattle compiler presence, with the
exact fix command for every gap, in human or `--json` form.
`toolchain install --dry-run` prints the pinned install plan for
this platform: what would be fetched, from where, and how to verify
it (pin the cloned commit, `sha256sum` any archive). It downloads
nothing without `--yes`, and with `--yes` the only fetch is a git
clone of the Rattle repository documented above; no unknown
binaries, ever. The compiler itself stays what it is: research
preview, x86-64 Linux only, hours to build.

`certify` emits a proof certificate: a JSON receipt binding a
contract file to its evidence files (test, fuzz, bench, or
proof-checker results) by SHA-256, with tool versions, a timestamp,
and a claims list where every claim is labelled by how it was
actually established: `proved`, `tested`, `fuzzed`, or
`benchmarked`. The honesty rule is enforced, not documented: a
claim needs matching evidence, and `proved` evidence must record
`"proof_checked": true`, so tests can never be dressed up as proof.
`certify verify` recomputes every hash and fails on tampering,
missing evidence, or unbacked claims. The certificate digest is
tamper-evidence, not a cryptographic identity signature, and the
certificate says so itself. Example in `examples/certify/`.

`abi` generates a C-ABI drop-in scaffold from a spec JSON naming
functions, types, and preconditions: a C header with declarations,
documented preconditions, and a synthesized
`<fn>_preconditions_hold` boundary guard per function; a compilable
C11 implementation stub (`<name>.c`, v0.18.0) where guard failure
records `<NAME>_ERR_PRECONDITION` in a thread-local slot read by
`<name>_last_error()` and returns the return type's error sentinel
(negative signed, 0 unsigned/bool, NULL pointer) before touching
outputs, and passing the guard reaches a TODO body recording
`<NAME>_ERR_NOT_IMPLEMENTED` with the same sentinel, so the stub
never fakes a result; a Python reference stub that checks
preconditions at runtime before raising `NotImplementedError`; and
a README with the drop-in path. Output is deterministic, same
spec byte-identical files. Compile check:
`cc -std=c11 -Wall -Wextra -Werror -c <name>.c`. Honest limit: a
scaffold, not a compiled verified binary. Until a Rattle backend
emits C-ABI objects, the guard and reference checks are the
contract made executable at the boundary. Example spec, a varint
decoder, in `examples/abi/`.

`mcp` is the rattle-mcp server vendored in: dependency-free MCP
over stdio (JSON-RPC 2.0, implemented by hand) giving coding
agents contract templates, a contract checker, the contract-first
brief, the family list, contract slicing/editing, and async swarm
tasks mid-task: `swarm_list` polls the ledger (read-only),
`swarm_claim` and `swarm_complete` move a task only with a
capability lease token granting `swarm:claim` / `swarm:complete`
(bound to the task or unbound; expired, revoked, wrong-scope, or
wrong-task leases are refused with the reason), and completion
still requires evidence hashes where the task declares them. The
ledger directory comes from the `ledger` argument,
`$RATTLE_SWARM_DIR`, or `.rattle-swarm`. It speaks both protocol
revisions, so old and new clients both work:

- Current `2026-07-28`, stateless: no `initialize` handshake, no
  sessions. Call `server/discover`, `tools/list`, `tools/call`
  directly, with per-request `_meta` carrying
  `io.modelcontextprotocol/protocolVersion` and
  `io.modelcontextprotocol/clientCapabilities`. Results carry
  `resultType: "complete"` and `serverInfo`; discover/list results
  also carry `ttlMs` and `cacheScope`. `ping` is removed in this
  revision; use `server/discover`. The server never initiates
  requests, so there is nothing to answer mid-call.
- Legacy `2024-11-05`: `initialize`, `ping`, `tools/list`,
  `tools/call` exactly as before.

An unsupported protocol version gets a clear JSON-RPC error naming
both supported versions. `rattle-kit mcp --json` prints server info
(including `protocolVersions`) and exits instead of serving.

Claude Code (`.mcp.json` or `claude mcp add`):

```json
{"mcpServers": {"rattle": {"command": "rattle-kit", "args": ["mcp"]}}}
```

Codex (`~/.codex/config.toml`):

```toml
[mcp_servers.rattle]
command = "rattle-kit"
args = ["mcp"]
```

`fmt` is the zero-option canonical formatter for contract
markdown: section order Requires, Ensures, Failure modes,
Assumptions, What a proof must cover; canonical `##` headings;
`-` list markers; no trailing whitespace; final newline. Content
is never rewritten, only layout, code fences untouched, and
formatting is idempotent. `--check` exits 1 listing files that
would change with a diff summary, for CI.

`lint` is the contract linter built for agents: every diagnostic
carries a stable code (RK001...), severity, file, line, message,
and a `fix` string an agent can apply without guessing. Rules:
missing sections, trivial ensures, vague words with nothing
checkable, TODO/admit/sorry placeholders, missing failure modes
and rejection, ensures weaker than requires. Heuristic only; it
never judges whether a contract is true.

`pkg` is the local package/lemma registry: content-addressed,
offline, deterministic. It ships seeded with the 14 contract
templates (untrusted parser, auth token, money, sandbox, SQL,
upload, rate limiter, webhook, session, password reset,
pagination, CSV import, effects boundary, constant-time compare),
each registered by SHA-256 with its
Ensures claims extracted verbatim. `pkg init` creates a local
registry seeded from that library; `pkg add` registers a contract
by hash (same name+version with a different hash is refused, bump
the version); `pkg list/search` query names and claims; `pkg
verify` recomputes every hash and fails on tampering. Honest
limit: hashes prove the file still says what was registered, not
that the claims are true; `certify` binds claims to evidence.

`lsp` is a minimal Language Server Protocol server for contract
markdown, hand-implemented JSON-RPC with Content-Length framing
over stdio, no dependencies. Full-sync documents; diagnostics come
from the same linter as `lint`, with stable RK codes and the
agent-applicable `fix` in every message; document symbols for
contract sections; hover explaining what each section is for;
formatting via the canonical `fmt` logic, idempotent. Point any
LSP client at `rattle-kit lsp` for `*.md` contract files.
`rattle-kit lsp --json` prints server info and exits. Honest
scope: contract markdown only, heuristic diagnostics, no Rattle
source code and no proofs.

`conformance` is the spec-by-tests: a shipped corpus of contract
fixtures (strong, weak, trivial, missing sections, messy layout,
a valid certificate and a tampered one) with expected
lint/scan/fmt/certify outcomes in `manifest.json`. The runner
executes the tools against the corpus and reports pass/fail per
case, `--json` for CI, exit 1 on any mismatch, exit 2 on a bad
corpus. Expectations are minimums (diagnostics that must be
present, one-sided score bounds), so a stricter implementation
still conforms; other implementations can run the same corpus
against their equivalents. Passing specifies heuristic tool
behaviour only and proves no contract true.

`classify` is the deterministic routing layer that makes every
other component faster and smarter about where to spend effort.
Three heuristic classifiers, scored features with evidence listed
per label so agents see why: `classify contract` labels a contract
by domain (parser, auth, money, crypto, storage, network, ui,
other), risk tier, proof-difficulty estimate, and the recommended
tools in order; `classify path` and `classify diff` label files by
sensitivity (the gate patterns plus workflow, dependency,
secret-file, infra, and database categories, so at least as strict
as `gate`), risk tier, and required evidence kinds; `classify
route` routes a task to the cheapest sufficient tier (local-tool,
small-model, large-model, human-review) with reasons, so
deterministic work spends zero model tokens and irreversible work
reaches a human first. `gate --classify` and `lint --classify` add
the classification to their JSON output. Results are cached by
content hash in `.rattle-cache/` with the hit reported, so repeat
runs are near-instant: classifying 100 contracts measured 0.55s
cold and 0.008s warm on the development machine. Honest limits:
keyword/feature heuristics, not ML and not proof; a label says
where to look first, never that anything is safe.

`lemma` is the composition layer over the seed library. Contracts
declare dependencies with a `## Depends on` section (one bullet
each, first slug names the lemma, rest is the reason) or an inline
`lemma:<name>` reference where a clause relies on it; a contract's
name is its file stem. `lemma graph [paths...]` (default: the seed
library) reports nodes, edges, a topological order with
dependencies first, missing dependencies, and cycles, exiting 1
on a cycle or a missing lemma. `lemma suggest <contract>` reuses
the `classify` domain and risk scoring to rank seed lemmas worth
depending on, each with its score and reasons, and prints the exact
bullet to add. `lemma check <contract>` flags two heuristic gaps:
secret, timing, or comparison talk with no constant-time clause or
`lemma:constant-time-compare` dependency (LK001), and side effects
(writes, network, time, randomness) with no `## Effects` section or
`lemma:effects-boundary` dependency (LK002), each with evidence
lines and a fix. The seed templates wire their real dependencies
(auth token, webhook, password reset, and session contracts depend
on constant-time compare; CSV import, file upload, sandbox, rate
limiter, and webhook depend on the effects boundary), so the
shipped graph is non-trivial, acyclic, and every seed template
passes `lemma check`. Honest limits: dependency parsing is exact,
but suggest and check are keyword heuristics, not proof; a clean
graph never says a contract is true or a dependency discharged,
and the constant-time template says plainly that a contract alone
does not prove timing.

`keyring` is our own Secret Service for headless Linux, built because
gnome-keyring is an apt package that vanishes when a VM is replaced,
and go-keyring clients (Antigravity CLI and friends) then cannot
persist OAuth tokens. Two layers. The vault is one encrypted file
(`~/.local/share/rattle-kit/keyring-vault.json`, mode 0600, atomic
writes): AES-256-GCM with the key derived by PBKDF2-HMAC-SHA256
(600,000 iterations). Crypto comes from a real library, the
`cryptography` package if installed, else OpenSSL libcrypto via
ctypes; if neither exists, keyring refuses to store secrets rather
than invent cryptography. The passphrase comes from
`RATTLE_KEYRING_PASSPHRASE` (or `--passphrase-env NAME`), never argv;
secret values come from `--value-env` or stdin, never argv; `list`
and `search` print metadata only, and `get` prints the value only
with explicit `--show`. The daemon, `keyring serve`, claims
`org.freedesktop.secrets` on the session bus and speaks the Secret
Service API (OpenSession plain, SearchItems, CreateItem, GetSecrets,
Delete, ReadAlias, Lock/Unlock, Properties, Introspect) over a
pure-Python D-Bus wire implementation, so it needs neither
gnome-keyring nor dbus-python:

```sh
export RATTLE_KEYRING_PASSPHRASE='...'   # from your secret manager
rattle-kit keyring init
dbus-run-session -- rattle-kit keyring serve   # or inside your session
```

The default collection is prompt-less and unlocked once the daemon
starts with the passphrase; that is the point on a headless box, and
also the limit: any process that can reach your session bus can read
secrets while the daemon runs, the plain session algorithm has no
transport encryption beyond the local unix socket, and a weak
passphrase is still guessable offline against the vault file. Local
developer keyring, not an HSM, not audited.

Run `rattle-kit <subcommand> --help` for each tool's full options.
The standalone repos (rattle-ensures, rattle-gate, rattle-review,
rattle-scan) remain available if you want just one piece.

## For agents (AGENTS.md)

Every subcommand supports `--json`. Errors exit non-zero with a
one-line `fix:` hint. Run in this order:

```sh
rattle-kit demo --json              # exit 0 toolchain works end to end
rattle-kit toolchain check --json   # exit 0 ready, 1 core tool missing
rattle-kit init my-project          # exit 0 scaffolded, 1 already exists
rattle-kit check my-project --json  # exit 0 structure ok, 1 findings, 2 bad path
rattle-kit scan contracts/ --json   # exit 0 strong enough, 1 weak contracts
rattle-kit fuzz run spec.json --json  # exit 0 holds, 1 counterexample, 2 bad spec
rattle-kit ensures scan src/ --json # contract coverage report
rattle-kit gate --json              # exit 0 evidence present, 1 sensitive change bare
rattle-kit review --base main --json  # exit 0 no weakening, 1 weakening found
rattle-kit bench bench.json --json  # exit 0 outputs match, 1 mismatch, 2 bad config
rattle-kit doctor --json            # exit 0 no failures, 1 blocking failure
rattle-kit scene check scene.json --json  # exit 0 spec ok, 1 errors, 2 bad spec
rattle-kit render scene.json --json # exit 0 rendered, 1 failed, 3 no Blender
rattle-kit certify issue contract.md --evidence tested=results.json --output cert.json --json # exit 0 issued, 2 unbacked claim
rattle-kit certify verify cert.json --json # exit 0 matches, 1 tampered/missing, 2 bad cert
rattle-kit abi spec.json --out dropin/ --json # exit 0 scaffolded, 2 bad spec
rattle-kit mcp --json               # server info; bare `mcp` serves JSON-RPC on stdio
rattle-kit fmt contracts/ --check --json  # exit 0 canonical, 1 would change, 2 bad path
rattle-kit lint contracts/ --json   # exit 0 clean, 1 diagnostics (each has a fix), 2 bad path
rattle-kit pkg search parser --json # seed library; add --registry <dir> for a local one
rattle-kit pkg verify --json        # exit 0 hashes match, 1 tampered/missing, 2 no registry
rattle-kit lsp --json               # server info; bare `lsp` serves LSP on stdio
rattle-kit conformance --json       # exit 0 corpus passes, 1 mismatch, 2 bad corpus
rattle-kit playground --json        # exit 0 page written, 1 exists (use --force), 2 bad path
rattle-kit classify contract contracts/parser.md --json  # domain/risk/tools + evidence, cached
rattle-kit classify diff --base main --json  # per-file sensitivity + required evidence
rattle-kit classify route "<task>" --json    # cheapest sufficient tier, with reasons
rattle-kit lemma graph contracts/ --json     # exit 0 acyclic+resolved, 1 cycle/missing, 2 bad path
rattle-kit lemma suggest contracts/auth.md --json  # ranked seed lemmas + reasons + bullet to add
rattle-kit lemma check contracts/auth.md --json    # exit 0 no gaps, 1 LK001/LK002 findings, 2 bad path
rattle-kit lemma query "<goal in plain words>" --json  # ranked lemmas + reasons + load order
rattle-kit keyring list --json                      # metadata only, never values; passphrase from env
rattle-kit keyring serve --json                     # daemon info; bare `serve` claims org.freedesktop.secrets
rattle-kit oracle contracts/x.md --target mod:fn --json  # exit 0 no counterexample, 1 counterexample/findings, 2 bad input
rattle-kit oracle repair contracts/x.md --json      # diff only; add --apply to write
rattle-kit hole contracts/ --json                   # exit 0 no holes, 1 holes found
rattle-kit abi import x.h --json                    # contract stubs + spec, TODO preconditions
rattle-kit assumed . --json                         # exit 0 current, 1 expired/undated assumption
rattle-kit target spec.json --json                  # per-target plans with honest status
rattle-kit equiv --old old:fn --new new:fn --json   # exit 0 equivalent on tested inputs, 1 counterexample, 2 bad input
rattle-kit receipt . --json                         # exit 0 nothing missing, 1 missing evidence listed, 2 bad path
rattle-kit receipt . --sign --signed-output signed.json --json  # signed envelope; key in keyring vault
rattle-kit receipt --verify-signed signed.json --json  # exit 0 signature ok, 1 altered/forged
rattle-kit oracle contracts/x.md --target mod:fn --packet  # FailurePacket envelope, same schema as below
rattle-kit fuzz run spec.json --packet              # exit 0 holds (no packets), 1 counterexample packets
rattle-kit equiv --old old:fn --new new:fn --packet # exit 0 equivalent, 1 mismatch packet
rattle-kit gate src/auth.py --packet                # exit 0 pass, 1 missing-evidence packets
rattle-kit infer src/mod.py --json                  # inferred draft + holes; exit 0, 2 bad module
rattle-kit swarm init --json                        # ledger in .rattle-swarm (tasks.json + events.jsonl)
rattle-kit swarm add "<title>" --contract contracts/x.md --budget-tokens 20000 --evidence-required gate-json --json # contract pinned by SHA-256
rattle-kit swarm route <task-id> --json             # tier local-tool|small|standard|frontier|human + reasons + budget estimate
rattle-kit handoff <task-id>                        # self-contained agent brief: contract slice, checks, budget, permissions, prior failures
rattle-kit swarm claim <task-id> --agent w1 --model <model> --json # exit 1 if pinned contract changed
rattle-kit swarm complete <task-id> --evidence gate.json --spend-tokens 9000 --json # evidence hashes required, prose done refused
rattle-kit swarm fail <task-id> --reason "<why>" --counterexample "<witness>" --json # kept as negative evidence
rattle-kit swarm events --since <seq> --json        # ordered harness observability stream
rattle-kit swarm verify --json                      # exit 0 event hash chain intact, 1 tampered
rattle-kit swarm lease issue --scope fs:read:contracts/* --scope tool:gate --subject w1 --task <id> --ttl-seconds 3600 --json  # token shown once, hash stored
RATTLE_LEASE_TOKEN=... rattle-kit swarm lease check --scope tool:gate --json  # exit 0 granted+active, 1 denied/expired/revoked
rattle-kit swarm lease revoke <lease-id> --json     # immediate revocation, event logged
rattle-kit swarm lease list --json                  # lease metadata only, never tokens
```

Harnesses managing many agents asked for "done" as checkable state,
not prose. `swarm` is that ledger: tasks pin their contract by
SHA-256 at add time (claim/complete refuse a changed contract, so a
worker cannot weaken its own spec), carry agent/model identity,
token/time budgets with recorded spend and over-budget flags, and
require evidence files or hashes to complete. Every transition
appends to a hash-chained JSONL event log (`swarm events --since`,
`swarm verify` detects edited history). `handoff` generates the
worker brief from ledger state so it cannot drift from the task.
Honest limits: local file ledger, hash chaining detects tampering
but does not prove authorship, budgets are recorded and flagged
rather than enforced inside other tools, routing is heuristic.

Harness next items, shipped in v0.17.0. Signed receipts:
`receipt --sign` HMAC-SHA256-signs the canonical receipt JSON with
a 32-byte key generated and held in the keyring vault (service
`rattle-kit`, account `receipt-signing`, never printed);
`receipt --verify-signed` recomputes and fails on any alteration.
Honest limit: HMAC is symmetric, verification needs the same vault
key; it detects tampering by anyone without the key and is not a
public-key signature or non-repudiation. FailurePacket: one schema
(`rattle-failure-packet/1`: tool, kind, severity, message,
obligation, clause, minimal witness, repair hint, context, plus a
content-addressed packet id) across `oracle --packet`,
`fuzz run --packet`, `equiv --packet`, and `gate --packet`, so a
harness repair loop parses one shape whatever failed; empty packet
list means that tool's checks passed, never that code is correct.
Capability leases: `swarm lease issue/check/revoke/list` grants a
worker attenuated scope strings (`fs:read:contracts/*`, `tool:gate`)
with expiry (default 1 hour, max 7 days) and optional task binding;
the token is shown once and only its SHA-256 is stored, revocation
is immediate and event-logged. A lease is checked by cooperating
tools, it is not an OS sandbox by itself. Lemma query-by-goal:
`lemma query "<goal>"` ranks seed (or `--path`) lemmas by keyword
evidence over name, headings, and clauses plus domain match, with
reasons, excerpts, the exact dependency bullet, and the dependency
closure in load order, so a harness checks the lemma cache before
spending model or solver tokens. Ranking is heuristic; read the
lemma before depending on it.

v0.19.0: `demo` end-to-end smoke command (init, check, lint,
classify, scan, receipt on a fresh scaffold, per-step timing,
`--json`, `--keep DIR`), lazy CLI imports (startup about 96 ms to
70 ms median on the build machine), parallel `doctor` probes with a
5 s timeout, and install docs corrected: rattle-kit is not on PyPI
yet, install from GitHub. Demo green means structure and heuristics
pass on templates; nothing is proved.

v0.18.0: MCP async tasks (`swarm_list`/`swarm_claim`/
`swarm_complete` with lease check, both protocol revisions), the
C11 backend slice above, and registry prep: full `pyproject.toml`
metadata (authors, classifiers, project URLs), `MANIFEST.in`, and
locally built sdist + wheel verified to carry the data templates
and conformance fixtures. Nothing is published to PyPI yet;
publishing is a separate, explicit step.

Falsify before you prove, never weaken a contract silently, and
treat exit 1 as "read the findings", not "retry blindly".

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

One composite action runs the whole CI gate: `gate` (a sensitive
change needs evidence), `lint` (contracts say enough to review),
and `fmt --check` (canonical contract layout), with one JSON
summary output.

```yaml
name: rattle
on: [push, pull_request]
jobs:
  contracts:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0          # so the gate base ref exists
      - id: rattle
        uses: gsing120/rattle-kit@v0.11.0
        with:
          path: .
          contracts-path: contracts
          base-ref: origin/main   # empty means HEAD~1, else gate skips
          fail-level: error       # error | warning | never
      - run: echo '${{ steps.rattle.outputs.summary-json }}'
```

Outputs: `summary-json` (per-check reports), `ok`, `errors`,
`warnings`. Heuristic checks only; a green run proves no contract
true. See limits below.

## Editor and playground

- `editors/vscode/`: VS Code scaffold, contract markdown
  highlighting plus live diagnostics from `rattle-kit lsp` over
  stdio, no build step. Install-from-source steps in its README.
- `rattle-kit playground`: writes one self-contained
  `playground.html`, zero external requests. Paste a contract, get
  lint-style feedback offline (missing sections, trivial ensures,
  vague words, missing rejection, placeholders). A heuristic subset
  of `rattle-kit lint`; nothing pasted leaves the machine.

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
