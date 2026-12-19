### Constant-Time Compare

Compare secret values (signatures, tokens, password hashes) so the time taken reveals nothing about how much of the guess was right.

> A contract template, not a proof. Adapt the clauses, get the contract approved, then prove or test against it. Inspired by Anthropic's Rattle requires/ensures style; not affiliated with Anthropic.

## Requires

- At least one compared value is secret: a signature, token, password hash, or API key whose bytes an attacker is trying to learn.
- Caller states the expected length, or compares fixed-length digests so length itself is not secret-dependent.
- A vetted constant-time comparison primitive is available for the platform; hand-rolled loops are a last resort, reviewed as such.

## Ensures

- No early exit: comparison examines every byte regardless of where the first difference is; equal and unequal inputs of the same length take the same path.
- No secret-dependent branches: control flow, loop counts, and error choice do not depend on secret bytes or on the position of a mismatch.
- No secret-dependent memory access: addresses read or written do not depend on secret values, so cache behaviour leaks nothing either.
- One generic failure: a mismatch is reported identically however close the guess was; no partial-match signal reaches the caller.

## Failure modes

- Plain equality or memcmp on a secret, returning at the first differing byte and leaking the correct prefix through timing.
- Length check first on a secret of attacker-chosen length, leaking the expected length before comparison starts.
- Compiler optimizing a hand-rolled constant-time loop back into an early-exit comparison.
- Trying several candidate secrets and stopping at the first match, leaking which candidate matched.

## Assumptions

- The platform primitive is actually constant-time on the target hardware; this contract states the requirement, it does not measure it.
- Honest limit: a contract alone does not prove timing. Timing is a property of compiled code and hardware; it needs a vetted primitive, disassembly or tooling checks, and measurement, none of which this template performs.
- Network jitter and other noise are not a defence; an attacker who can repeat the request can average them away.

## What a proof must cover

- For any two same-length inputs, the sequence of branches and memory accesses is identical, independent of the secret bytes.
- The result is correct: equal inputs accept, any differing byte rejects, with no truncation or prefix acceptance.
- Length handling reveals at most the stated public length, never secret content.

## Depends on

- lemma:effects-boundary - timing is an observable effect; declaring it keeps the leak channel in the open
