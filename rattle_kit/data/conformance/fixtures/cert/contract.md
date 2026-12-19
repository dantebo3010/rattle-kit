# Contract: untrusted parser

## Requires

- Input is attacker-controlled bytes, length at most `max_len`.
- `max_len` is at most 1048576.

## Ensures

- Output length is at most `max_len`; invalid input is rejected
  with no partial state mutated.
- Every output byte is derived from input bytes within `max_len`.

## Failure modes

- Oversized input is rejected before allocation.
- Malformed input is rejected with an error, never a partial parse.

## Assumptions

- The allocator honours stated limits.
- The caller enforces `max_len` at the transport boundary.

## What a proof must cover

- Output bound, rejection of invalid input, and no partial state.
