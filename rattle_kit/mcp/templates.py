"""Embedded contract templates for common security boundaries.

These are plain-English contract skeletons in the spirit of Anthropic's
Rattle (requires/ensures). They are starting points for a human-approved
contract, not proofs and not production guarantees.
"""

TEMPLATES = {
    "parser": """# Contract: Untrusted Parser

## Requires
- Input is an arbitrary byte string from an untrusted source; no length,
  encoding, or structure may be assumed.
- A maximum input size and maximum expansion ratio are configured.

## Ensures
- The parser is total: every input either parses to a value or returns a
  structured error. It never panics, hangs, or reads out of bounds.
- On success, the value agrees with the reference (twin) specification
  for that input.
- Output size never exceeds the configured expansion bound.
- No allocation is proportional to an unvalidated length field.

## Failure modes
- Truncated input, trailing garbage, overlapping/aliased structures,
  decompression bombs, integer overflow in length fields.

## Assumptions
- The reference specification is the definition of correct.
- Resource limits are enforced by the caller/environment as configured.
- Rattle is a research preview; this contract is evidence, not a proof
  of production safety.
""",
    "auth": """# Contract: Auth Token Check

## Requires
- The token, signature, and expected issuer/audience are supplied by the
  caller; the signing key is trusted and not attacker-controlled.
- Current time is supplied explicitly, not read from an untrusted source.

## Ensures
- Soundness first: a token is accepted only if the signature verifies
  over the canonical signed bytes, the issuer and audience match, and
  the token is neither expired nor not-yet-valid.
- Any malformed token is rejected with the same outward error shape as
  an invalid signature (no oracle distinguishing failure reasons).
- No claim from an unverified token influences any decision.

## Failure modes
- Algorithm confusion, canonicalization mismatches, clock skew,
  replay, key confusion between issuers.

## Assumptions
- Constant-time comparison is required in implementation but is
  honestly out of scope for a functional proof today.
- Key storage and rotation are handled outside this contract.
- Rattle is a research preview; this contract is evidence, not a proof
  of production safety.
""",
    "money": """# Contract: Money Arithmetic

## Requires
- Amounts are integer minor units (or an exact decimal type); no binary
  floating point anywhere in the path.
- Currency and scale are explicit and match across operands.

## Ensures
- Conservation: total value before equals total value after, except for
  explicitly named fees/taxes, each stated in the contract.
- Rounding happens in exactly one named step, with a named mode
  (e.g. half-even), and nowhere else.
- No overflow: every intermediate is range-checked or proven in range.
- A failed operation changes no balances (atomicity).

## Failure modes
- Double rounding, silent truncation, currency mismatch, negative
  amounts where forbidden, partial application on error.

## Assumptions
- The ledger/store provides the atomicity primitive named above.
- Exchange rates, if any, are inputs, not computed here.
- Rattle is a research preview; this contract is evidence, not a proof
  of production safety.
""",
    "sandbox": """# Contract: Sandbox Permission Check

## Requires
- The requested action, the subject's capabilities, and the target
  resource are supplied explicitly.
- Resource identifiers are canonicalized before the check.

## Ensures
- Deny by default: access is granted only if a capability explicitly
  covers the canonicalized target and action.
- Capability non-amplification: a subject can never gain, delegate, or
  widen a capability it does not already hold.
- The check and the use refer to the same canonical resource
  (no time-of-check/time-of-use gap on the identifier).

## Failure modes
- Path traversal and symlink escapes, aliasing between names,
  confused-deputy requests, stale capability after revocation.

## Assumptions
- The enforcement point cannot be bypassed by another entry path.
- Revocation propagation timing is stated by the caller.
- Rattle is a research preview; this contract is evidence, not a proof
  of production safety.
""",
}

ALIASES = {
    "untrusted-parser": "parser",
    "untrusted_parser": "parser",
    "auth-token-check": "auth",
    "auth_token": "auth",
    "token": "auth",
    "money-arithmetic": "money",
    "sandbox-permission-check": "sandbox",
    "permission": "sandbox",
}


def get_template(name):
    """Return template markdown for name, or None if unknown."""
    key = ALIASES.get(name, name)
    return TEMPLATES.get(key)
