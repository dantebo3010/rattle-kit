# Contract: untrusted parser

Boundary: bytes an attacker controls enter here. Everything downstream
trusts the parsed value, so this is the highest-value place to prove
something. Examples: decompression, archive extraction, image or PDF
decoding, a wire protocol frame, a file format header.

## Requires

- The input is a finite byte sequence. State the maximum length you
  accept, and what happens above it.
- No assumption about the input being well-formed, UTF-8, NUL-free,
  or produced by a friendly encoder.
- State any environment assumptions (endianness, word size, available
  memory) explicitly. Nothing checks them at run time.

## Ensures

- For every possible input, the parser either rejects it with a
  defined error or returns a value that satisfies the format spec.
  There is no third outcome: no panic, no hang, no out-of-bounds read,
  no unbounded allocation.
- The returned value, when re-encoded, represents the same meaning as
  the input bytes that were consumed. State how many bytes are
  consumed and what happens to trailing bytes.
- Resource bounds hold for hostile input too: output size, recursion
  depth, and work performed are bounded by a stated function of the
  input length (decompression bombs are a contract violation, not a
  surprise).
- Length and offset fields from the input are never trusted to size
  an allocation or index a buffer without a proved bound.

## Failure modes to name in the contract

- Truncated input at every field boundary.
- Length prefixes that overflow, wrap, or disagree with the actual
  remaining bytes.
- Nested or recursive structures with attacker-chosen depth.
- Duplicate, overlapping, or out-of-order fields where the spec
  forbids them.
- Compression ratios that expand a small input into unbounded output.

## What a proof must cover

- Totality: termination and panic-freedom on all inputs, not just
  valid ones (mark the entry point `#[total]` in Rattle terms).
- The decode function agrees with a small, slow, obviously-correct
  reference decoder (the "twin" or spec) on every input. This is the
  pattern in Anthropic's verified zlib example: a short specification
  that several fast implementations must all match.
- Every allocation size and index is proved in bounds from the
  contract, not checked hopefully at run time.
- Error cases are part of the theorem: rejected inputs are exactly
  the inputs the spec rejects, no more (availability) and no fewer
  (safety).

## Assumptions

- List them here. Example: the x86-64 Linux model matches the real
  processor and kernel; no debugger is attached; nobody writes to
  this process's memory through /proc. Rattle proofs end at that
  model, and its match with real hardware is tested, not proved.
- Rattle is a research preview with known holes and no security
  audit. A checked proof here is strong evidence, not a production
  guarantee.
