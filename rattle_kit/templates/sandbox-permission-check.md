# Contract: sandbox permission check

Boundary: code or content you do not trust asks to do something, and
this check decides. Examples: a plugin or agent tool call requesting
file, network, or shell access; a skill requesting capabilities; a
tenant requesting a resource; path access inside a workspace root.

## Requires

- The request is fully attacker-controlled: the requested action,
  every path, URL, and argument, and any claimed identity or role.
- The policy (allowlist, capability set, workspace root) is an
  explicit input, stated in a form a human can review. The contract
  names who can change the policy and how.
- State what identity the caller has already proved before this
  check, and treat everything not proved as untrusted.
- State the environment the decision will be enforced in: same
  process, separate process, operating-system sandbox. A check whose
  result is enforced elsewhere must say how the decision and the
  action stay bound together.

## Ensures

- Deny by default: anything not explicitly allowed by the policy is
  refused, including actions and argument shapes the policy author
  never thought of.
- The decision is made on the canonical form of the request: paths
  are normalized and resolved (dot segments, symlinks, case, Unicode
  normalization) before comparison, URLs are parsed before host
  checks, and the thing checked is the thing executed.
- No time-of-check/time-of-use gap inside the contract's scope: if
  the resource can change between check and use, the contract states
  how that is prevented or why it is acceptable.
- Capabilities do not amplify: a granted permission cannot be
  combined with another to reach an action neither allows alone,
  unless the policy says so explicitly.
- Every decision, allow or deny, is logged with the canonical
  request and the policy rule that decided it.

## Failure modes to name in the contract

- Path traversal and symlink escapes from an allowed root.
- Prefix matching on strings instead of path components
  (/workspace-evil passing a /workspace check).
- URL parsing differentials: credentials in the URL, fragments,
  non-standard ports, redirect to a disallowed host after an allowed
  first hop.
- Argument injection: an allowed command with attacker-chosen flags
  that turn it into a different command.
- Policy read from a location the sandboxed code can write.

## What a proof must cover

- Soundness: every allowed request satisfies the policy predicate on
  its canonical form. State the predicate separately from the code
  that enforces it, so the policy itself can be reviewed.
- Canonicalization correctness: normalization is idempotent and
  cannot map a disallowed resource onto an allowed name.
- Completeness for the intended use: the legitimate requests the
  feature exists for are allowed, so the sandbox is not bypassed
  socially by turning it off.
- Honest limit: a proof about this check says nothing about the
  enforcement mechanism outside it. If the operating system, browser,
  or host process can be escaped another way, list that under
  assumptions, not under guarantees.

## Assumptions

- List them here. Example: the policy file is writable only by the
  operator; the enforcement point cannot be reached without passing
  this check; the x86-64 Linux model matches the real machine.
- Rattle is a research preview with known holes and no security
  audit. A checked proof here is strong evidence, not a production
  guarantee.
