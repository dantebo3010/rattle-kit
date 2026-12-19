### Untrusted Parser

Parse attacker-controlled bytes (archives, images, documents, wire formats) without crashing, hanging, or escaping resource bounds.

> A contract template, not a proof. Adapt the clauses, get the contract approved, then prove or test against it. Inspired by Anthropic's Rattle requires/ensures style; not affiliated with Anthropic.

## Requires

- Input is an arbitrary byte sequence of length at most a stated maximum; no byte is trusted.
- Caller states explicit limits: maximum input size, maximum output size, maximum nesting depth, and maximum total work or time budget.
- A reference specification (a slow, obviously-correct twin decoder) defines the accepted language and the meaning of every accepted input.

## Ensures

- Totality: for every input, the parser terminates within the stated work bound and returns either a value or a clean rejection; it never panics, aborts, or reads out of bounds.
- Twin agreement: every accepted input produces exactly the value the reference specification produces for that input; every input the specification rejects is rejected.
- Bounded expansion: output size never exceeds the stated maximum, checked before allocation, so decompression bombs are rejected rather than expanded.
- No partial effects: on rejection, no caller-visible state has been mutated and no partially built value escapes.

## Failure modes

- Length fields that lie about the remaining input, causing over-reads or huge allocations.
- Nesting depth exhaustion (deeply nested structures) causing stack overflow.
- Integer overflow in size arithmetic wrapping a large allocation into a small one.
- Ambiguous or overlapping encodings accepted differently by this parser and a downstream consumer (parser differential).
- Error paths that leak uninitialized memory or leave a half-valid object usable by the caller.

## Assumptions

- The reference specification itself correctly describes the intended format; a proof against a wrong spec proves the wrong thing.
- The allocator honours the stated limits and reports failure instead of aborting.
- Side channels (timing, cache) are out of scope unless a constant-time clause is added explicitly.

## What a proof must cover

- Agreement with the twin specification on all inputs, not sampled ones.
- Termination and the work bound, including on adversarial inputs crafted to maximise backtracking or expansion.
- Every allocation size is checked against the limits before allocation, with overflow-free arithmetic.
- Rejection is total: every malformed input reaches a rejection path, never an undefined state.
