### Rate Limiter

Limit how often a subject may perform an operation, fairly and without the limiter itself becoming the bottleneck or the bypass.

> A contract template, not a proof. Adapt the clauses, get the contract approved, then prove or test against it. Inspired by Anthropic's Rattle requires/ensures style; not affiliated with Anthropic.

## Requires

- Each request carries a subject key (account, IP, API key) whose trust level is stated; spoofable keys are treated as weak signals.
- Caller states the limit, the window or refill rate, and whether the limit is per subject, per resource, or both.
- Time comes from a monotonic clock; wall-clock jumps must not reset or freeze limits.

## Ensures

- Bounded admission: in any window, admitted requests per subject never exceed the stated limit plus a stated burst allowance.
- Fairness: one subject exhausting its allowance does not consume another subject's allowance.
- Fail behaviour is explicit: if the limiter store is unavailable, the system either fails open or closed by stated policy, never accidentally.
- Bounded state: memory per subject is constant, and idle subject state expires, so key-spraying cannot exhaust memory.

## Failure modes

- Distributed bypass: limits enforced per instance, so N instances multiply the effective limit.
- Key spoofing via forwarded-for headers trusted without a proxy allowlist.
- Clock manipulation or window-boundary bursts doubling the effective rate.
- Unbounded per-key state enabling memory exhaustion by inventing keys.
- Retry storms: rejected clients retrying in sync and overwhelming the limiter.

## Assumptions

- Subject identity is as trustworthy as stated; strong limits need authenticated subjects.
- Shared-store deployments accept the stated consistency model (for example approximate counts).
- Clients honour retry-after guidance; the limiter cannot force good behaviour.

## What a proof must cover

- Admission count per subject respects the bound under concurrent requests, not just sequential ones.
- State size stays bounded regardless of the number of distinct keys presented.
- Window arithmetic is overflow-free and monotonic-clock based.

## Depends on

- lemma:effects-boundary - the monotonic clock is a declared effect
