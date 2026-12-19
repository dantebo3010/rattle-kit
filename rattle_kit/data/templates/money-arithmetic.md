### Money Arithmetic

Move, split, convert, and round monetary amounts so value is conserved and rounding happens once, in the open.

> A contract template, not a proof. Adapt the clauses, get the contract approved, then prove or test against it. Inspired by Anthropic's Rattle requires/ensures style; not affiliated with Anthropic.

## Requires

- Amounts are integers in minor units (cents) or exact decimals; binary floating point is never used for stored value.
- Every amount carries an explicit currency; operations between different currencies are rejected unless an explicit conversion rate is supplied.
- Caller states the single rounding rule (mode and where it applies) before any computation begins.

## Ensures

- Conservation: the sum of debits equals the sum of credits in every transfer, split, or fee deduction; value is neither created nor destroyed except by named mint/burn operations.
- Single rounding step: rounding happens exactly once at the named step, with the remainder accounted to a named account or reported, never silently dropped.
- Overflow freedom: no intermediate result wraps or exceeds the representable range; out-of-range results are rejected, not truncated.
- Non-negativity where required: balances that must not go negative are checked before the debit is applied.

## Failure modes

- Floating point drift accumulating across many small transactions.
- Rounding at every step instead of once, systematically favouring one side.
- Currency mixing: adding amounts in different currencies as if they were one.
- Integer overflow on large amounts or multiplied rates.
- Partial application: debit succeeds, credit fails, value vanishes.

## Assumptions

- The minor-unit scale for each currency is fixed and known (for example two digits for most, zero or three for some).
- Exchange rates, when used, come from a trusted source and are recorded with the transaction.
- Atomicity of the surrounding store (both legs commit or neither) is provided by the caller or database.

## What a proof must cover

- Conservation holds for all inputs, including splits into many parts with remainders.
- The rounding rule is applied once and the remainder is exactly accounted.
- No arithmetic path overflows for inputs within the stated bounds, and out-of-bounds inputs are rejected.
