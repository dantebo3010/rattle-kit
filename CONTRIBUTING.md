# Contributing

The most valuable contribution is a new contract template for a real
security boundary, written the way the existing four are:

1. Add `rattle_kit/templates/<name>.md` with Requires, Ensures,
   failure modes, what a proof must cover, and Assumptions sections.
   Plain English first; the contract is what a human reviews.
2. Register the name in `TEMPLATE_NAMES` in `rattle_kit/scaffold.py`.
3. Add a test asserting the template carries the required sections.
4. One template per PR keeps review fast.

Template ideas: rate limiter, idempotency-key handling, file upload
validation, SQL query builder, deserialization of session data,
feature-flag evaluation, ledger double-entry posting.

Two rules that do not bend:

- Never claim anything is proved or production-safe. Rattle is a
  research preview with known holes and no security audit, and
  rattle-kit only checks structure. Templates and docs must keep
  saying so.
- Every template names its assumptions and its honest limits,
  including what a proof cannot cover (for example, constant-time
  behaviour). A template that oversells is worse than no template.

Bug reports where `check` passes a contract it should flag, or flags
one it should pass, are just as valuable. Include the contract file
and the check output.
