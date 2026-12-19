# Contract: auth token check

Boundary: a presented credential decides who the caller is. A bug
here is not a crash, it is silent impersonation. Examples: verifying
a signed token, comparing an API key, checking a session cookie,
validating a webhook signature.

## Requires

- The token, signature, and any claimed identity fields are fully
  attacker-controlled, including their lengths and encodings.
- The secret key and the expected values are stated as inputs with
  their own preconditions (length, format, where they came from).
- The current time, if expiry is checked, is an explicit input with a
  stated clock-skew allowance. Do not hide it as a global read.
- State what the caller has already established before this check
  runs (for example, transport security), and what it has not.

## Ensures

- Acceptance implies authenticity: the check returns "accept" only
  if the signature or secret comparison succeeds over exactly the
  bytes the contract names. Name the canonical byte string that is
  signed; ambiguity there is where real systems break.
- Every field that influences the decision (subject, audience,
  expiry, scopes) is inside the authenticated bytes. Nothing
  security-relevant is read from an unauthenticated part.
- Expired, not-yet-valid, wrong-audience, and malformed tokens are
  rejected, and rejection is the default for anything unrecognized:
  unknown algorithm identifiers, unknown versions, duplicate fields.
- The result distinguishes "reject" from "error" only in ways that
  do not leak which part failed to an unauthenticated caller.

## Failure modes to name in the contract

- Algorithm confusion: the token chooses the verification algorithm,
  including "none" or a weaker one.
- Canonicalization gaps: two different byte strings that parse to
  the same claims, or one byte string that parses two ways.
- Truncated or extended signatures, empty secrets, type confusion
  between string and numeric claim values.
- Expiry compared in the wrong unit, or against an attacker-influenced
  clock.
- Error paths that fall through to accept.

## What a proof must cover

- Soundness: no input is accepted unless it satisfies the full
  predicate above. This direction is the security theorem; state it
  first and prove it first.
- Completeness: a correctly issued, unexpired token is accepted, so
  the check is not vacuously rejecting everything.
- The parser feeding this check meets the untrusted-parser contract;
  authentication over ambiguously parsed bytes proves little.
- Honest limit: Rattle cannot currently prove constant-time behaviour,
  so timing side channels in secret comparison are outside the proof.
  Use a constant-time comparison primitive and say so here.

## Assumptions

- List them here. Example: the key was generated and stored securely
  outside this code; the clock source is trustworthy within the
  stated skew; the x86-64 Linux model matches the real machine.
- Rattle is a research preview with known holes and no security
  audit. A checked proof here is strong evidence, not a production
  guarantee.
