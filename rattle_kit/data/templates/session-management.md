### Session Management

Issue, rotate, and revoke login sessions so a stolen or fixated session id cannot become a durable account takeover.

> A contract template, not a proof. Adapt the clauses, get the contract approved, then prove or test against it. Inspired by Anthropic's Rattle requires/ensures style; not affiliated with Anthropic.

## Requires

- Session ids are bearer secrets; whoever presents one is treated as the subject until it expires or is revoked.
- Ids are generated with a stated minimum entropy from a cryptographic random source.
- Caller states idle timeout, absolute lifetime, and which events (login, privilege change, password change) force rotation.

## Ensures

- Unguessability: session ids have at least the stated entropy and are never derived from user data, counters, or timestamps.
- Rotation on privilege change: login and any privilege escalation issue a fresh id and invalidate the old one, defeating fixation.
- Bounded lifetime: sessions expire at the earlier of idle timeout and absolute lifetime, checked on every request.
- Revocation works: logout, password change, and administrative revoke invalidate the session server-side immediately, not just the cookie.

## Failure modes

- Session fixation: attacker plants an id, victim logs in with it, attacker reuses it.
- Predictable ids from weak randomness or sequential counters.
- Sessions that never expire or survive password changes.
- Cookie flags missing (HttpOnly, Secure, SameSite) exposing the id to script or network attackers.
- Concurrent-session confusion: rotation races leaving two valid ids where policy allows one.

## Assumptions

- Transport is TLS, so ids are not exposed in transit.
- The session store is trusted; its compromise is out of scope but ids are stored hashed where feasible.
- Clock used for expiry is trusted and monotonic enough for timeout purposes.

## What a proof must cover

- Every accepted session id was issued by the server, is unexpired, and has not been revoked or rotated away.
- After a rotation event, the previous id is accepted nowhere.
- Expiry and revocation checks happen on every authenticated request, with no cached bypass.

## Depends on

- lemma:constant-time-compare - session id comparison must not leak timing
- lemma:effects-boundary - clock and randomness for expiry and id generation are declared effects
