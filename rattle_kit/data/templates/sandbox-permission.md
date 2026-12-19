### Sandbox Permission Check

Decide whether sandboxed code may perform an operation on a resource, denying by default and never amplifying capability.

> A contract template, not a proof. Adapt the clauses, get the contract approved, then prove or test against it. Inspired by Anthropic's Rattle requires/ensures style; not affiliated with Anthropic.

## Requires

- Every request names a subject, an operation, and a resource; all three may be attacker-influenced strings.
- The policy is a finite, explicit allowlist; anything not listed is denied.
- Resource names are canonicalized (paths resolved, encodings decoded, case rules stated) before any policy lookup.

## Ensures

- Deny by default: a request is allowed only if an explicit policy entry matches the canonicalized subject, operation, and resource.
- No capability amplification: a subject can never obtain, through delegation, aliasing, or path tricks, access beyond what its own policy entries grant.
- Canonicalization soundness: two names that refer to the same resource canonicalize to the same string, so policy cannot be bypassed by spelling.
- Check-use consistency: the resource checked is the resource used; the design states how time-of-check/time-of-use races are prevented (handles, not re-resolved names).

## Failure modes

- Path traversal via dot-dot segments, symlinks, or encoded separators escaping the sandbox root.
- Prefix matching bugs: allowing /srv/data also allowing /srv/data-secret.
- Unicode or case folding differences between the checker and the filesystem.
- TOCTOU: swapping a symlink between the check and the open.
- Confused deputy: a privileged helper acting on attacker-chosen resources without re-checking the original subject.

## Assumptions

- The underlying OS primitives (openat-style relative opens, capability handles) behave as documented.
- The policy itself expresses the intended access; this contract enforces policy, it does not judge it.
- Subjects cannot forge identity; authentication of the subject happens before this check.

## What a proof must cover

- Every allowed request matches an explicit policy entry for its canonicalized form.
- Canonicalization is idempotent and agrees with the resource resolver on aliasing.
- No sequence of allowed operations yields access outside the policy (non-amplification).

## Depends on

- lemma:effects-boundary - a permission is a declared effect set; deny anything undeclared
