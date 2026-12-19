### Webhook Signature

Accept incoming webhooks only from the real sender, exactly once, even though the endpoint is public.

> A contract template, not a proof. Adapt the clauses, get the contract approved, then prove or test against it. Inspired by Anthropic's Rattle requires/ensures style; not affiliated with Anthropic.

## Requires

- Request body bytes and all headers are attacker-controlled until the signature verifies.
- The signing secret is shared only with the sender and rotatable without downtime (two active secrets during rotation).
- Sender signs a stated canonical string that includes a timestamp and the raw body.

## Ensures

- Authenticity: an event is acted on only if the signature verifies over the exact raw bytes received, using a constant-time comparison.
- Freshness: events older than a stated tolerance, or from the future beyond tolerance, are rejected, bounding replay.
- Idempotency: each event id is processed at most once; replays and retries return the original outcome without re-applying effects.
- Raw-body rule: verification happens before any parsing or re-serialization of the payload.

## Failure modes

- Verifying against a re-serialized JSON body whose bytes differ from what was signed.
- Missing timestamp in the signed material, enabling indefinite replay.
- Non-constant-time signature comparison leaking the expected value byte by byte.
- Processing before verifying: side effects applied, then signature checked.
- Duplicate delivery (sender retries) applying a payment or state change twice.

## Assumptions

- Sender and receiver clocks are within the stated tolerance under normal operation.
- The event-id store retains ids at least as long as the sender may retry.
- Secret rotation overlap is handled by trying each active secret without leaking which matched.

## What a proof must cover

- No event is acted on without a valid signature over its exact bytes and a fresh timestamp.
- Each event id causes its effects at most once, under concurrent duplicate deliveries.
- Rejection reveals nothing beyond a generic failure to unauthenticated callers.

## Depends on

- lemma:constant-time-compare - signature comparison must not leak timing
- lemma:effects-boundary - idempotency bounds the effects each event may cause
