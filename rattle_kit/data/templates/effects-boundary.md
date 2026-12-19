### Effects Boundary

Declare every effect a component may have (reads, writes, network, time, randomness) so nothing it does to the outside world is a surprise.

> A contract template, not a proof. Adapt the clauses, get the contract approved, then prove or test against it. Inspired by Anthropic's Rattle requires/ensures style; not affiliated with Anthropic.

## Requires

- Caller states the declared effect set up front: which stores may be read, which may be written, which network peers may be contacted, and whether clock or randomness may be consulted.
- Every dependency that can cause an effect is passed in explicitly; no ambient globals, singletons, or hidden service lookups.
- Time and randomness enter through named ports (a clock, a random source) so tests and proofs can fix or bound them.

## Ensures

- No undeclared effect: every read, write, network call, clock read, and random draw the component performs is in the declared effect set, and nothing outside the set is touched.
- Purity where claimed: a component declared pure performs no writes, no network access, and consults neither clock nor randomness; same inputs, same outputs.
- Effects are attributable: each declared effect names the operation that may cause it, so a reviewer can trace every write or call back to a clause that allows it.
- Failure atomicity is stated: if an effect fails partway, the contract says which earlier effects stand, which are rolled back, and what the caller observes.

## Failure modes

- A helper quietly writing a cache, log, or metrics record that no clause declared.
- Reading the wall clock or a global random source inside logic claimed to be pure, making outputs irreproducible.
- A retry loop multiplying a declared single write or network call into many.
- Effects leaking through error paths: partial writes or notifications sent before validation finishes.

## Assumptions

- The runtime or review process can observe effects at the boundary (ports, wrappers, or audit logs); an unobservable effect cannot be checked against the declaration.
- Declared effect sets are reviewed when dependencies change, not only when this contract changes.

## What a proof must cover

- Every execution path, including error and retry paths, performs only effects in the declared set.
- A component declared pure is deterministic: equal inputs give equal outputs with no observable state change.
- Partial failure leaves the system in one of the states the contract names, never an unreported middle state.
