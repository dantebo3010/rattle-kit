### Password Reset

Let a locked-out user regain access without giving an attacker a cheaper way in than guessing the password.

> A contract template, not a proof. Adapt the clauses, get the contract approved, then prove or test against it. Inspired by Anthropic's Rattle requires/ensures style; not affiliated with Anthropic.

## Requires

- Reset requests are unauthenticated and attacker-initiated for arbitrary accounts.
- The reset token is delivered over a channel the account owner controls (for example email), whose compromise is out of scope.
- Caller states token entropy, token lifetime, and rate limits per account and per source.

## Ensures

- Unguessable, single-use tokens: each token has stated entropy, expires within the stated lifetime, and is invalidated after first use or after a newer token is issued.
- No account enumeration: responses to reset requests are indistinguishable for existing and non-existing accounts, in content and timing as far as feasible.
- Session invalidation: a successful reset revokes all existing sessions and remember-me tokens for the account.
- Bounded guessing: attempts against a token and requests per account are rate limited, and tokens are stored hashed.

## Failure modes

- Predictable or low-entropy tokens, or tokens derived from account data.
- Tokens that remain valid after use, after expiry, or after a newer reset.
- Enumeration oracles revealing which emails have accounts.
- Reset links leaking via referrer headers, logs, or browser history on shared machines.
- Old sessions surviving the reset, so the attacker who prompted it keeps access.

## Assumptions

- The delivery channel reaches only the account owner.
- Support staff cannot bypass the flow by issuing tokens manually outside it.
- Email or message templates never include the current password or other secrets.

## What a proof must cover

- A password changes only on presentation of a live, unused token bound to that account.
- Token guessing succeeds with at most negligible probability within the rate limits and lifetime.
- After reset, no previously issued session or token remains valid.

## Depends on

- lemma:constant-time-compare - token comparison and enumeration responses must not leak timing
- lemma:rate-limiter - bounded guessing is a rate limit per account and source
