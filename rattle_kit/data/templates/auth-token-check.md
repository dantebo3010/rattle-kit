### Auth Token Check

Verify a signed bearer token (JWT-style or opaque signed token) so that only genuinely issued, unexpired tokens for the right audience are accepted.

> A contract template, not a proof. Adapt the clauses, get the contract approved, then prove or test against it. Inspired by Anthropic's Rattle requires/ensures style; not affiliated with Anthropic.

## Requires

- Token bytes are fully attacker-controlled; the signing key is secret and never derived from token contents.
- Caller supplies the expected issuer, audience, current time from a trusted clock, and the set of acceptable algorithms as an allowlist.
- Key material is identified by a key id that resolves only against a trusted key store, never a URL or path taken from the token.

## Ensures

- Soundness first: a token is accepted only if its signature verifies under a trusted key, its algorithm is on the allowlist, and issuer, audience, expiry, and not-before all check out.
- Canonical verification: the signature is checked over exactly the bytes that were signed; no re-serialization step can change what was verified versus what is acted on.
- No algorithm confusion: a token cannot downgrade to none, or reinterpret a public key as an HMAC secret.
- Fail closed: every malformed, expired, or unverifiable token is rejected with no partial identity attached.

## Failure modes

- Accepting unsigned or none-algorithm tokens.
- Key confusion between asymmetric public keys and symmetric secrets.
- Fetching verification keys from an attacker-supplied URL or path in the token header.
- Clock skew handling that quietly extends expiry without bound.
- Comparing signatures with early-exit equality, leaking timing.

## Assumptions

- The trusted clock is approximately correct and monotonic enough for expiry checks.
- The key store contains only keys the issuer actually controls, and rotation revokes compromised keys.
- Constant-time comparison is required of the implementation but is a property of the code path, stated here so it is not forgotten; many proof systems cannot yet prove it.

## What a proof must cover

- No accepted token exists that was not signed by a trusted key over its exact presented bytes.
- Every claim acted on (subject, audience, expiry) comes from the verified payload, never from unverified header fields.
- All rejection paths are reachable and total: malformed input cannot fall through to acceptance.

## Depends on

- lemma:constant-time-compare - signature comparison must not leak timing
- lemma:effects-boundary - current time comes from a trusted clock, a declared effect
