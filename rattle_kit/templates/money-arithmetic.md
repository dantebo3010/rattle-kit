# Contract: money arithmetic

Boundary: amounts, fees, taxes, splits, and balances. Bugs here do
not crash; they quietly create or destroy money. Examples: splitting
a payment between parties, applying a percentage fee, currency
conversion, interest accrual, refund calculation.

## Requires

- Every amount is an integer count of the smallest unit (cents), or
  a fixed-point value with a stated scale. Floating point is not an
  acceptable representation; say so in the contract.
- State the currency of every amount. Arithmetic between currencies
  without an explicit conversion step is a contract violation.
- State the allowed range of each input, including whether zero and
  negative amounts (refunds, reversals) are permitted, and the
  maximum magnitude the arithmetic must handle without overflow.
- Rates and percentages arrive as exact rationals (numerator and
  denominator), not decimal approximations.

## Ensures

- Conservation: the sum of the parts equals the whole, exactly, on
  every input. If a split of 100 cents among three parties yields
  33, 33, and 34, the contract states who receives the remainder cent
  and why, deterministically.
- Rounding happens once, at a named step, in a named direction
  (half-up, half-even, toward zero). No intermediate rounding.
- No overflow, underflow, or wraparound for any input inside the
  stated range; inputs outside the range are rejected, not clamped
  silently.
- Monotonicity where it should hold: a larger input never produces a
  smaller fee, payout, or balance, unless the contract says why.
- Idempotence where it should hold: applying the same adjustment
  twice with the same identifier changes the balance once.

## Failure modes to name in the contract

- Remainder cents dropped or duplicated in a split.
- Percentage applied to the wrong base (pre-tax vs post-tax,
  gross vs net).
- Overflow in intermediate multiplication before division brings the
  value back into range.
- Negative amounts taking a different rounding path than positive
  ones, so a charge and its refund do not cancel.
- Currency or scale mismatch between inputs that type-check as plain
  integers.

## What a proof must cover

- Conservation and rounding properties for all inputs in range, not
  sampled examples. These are exactly the properties testing misses
  because the failing amounts are rare and specific.
- Overflow-freedom of every intermediate value, which usually means
  proving bounds on inputs first and choosing a wider intermediate
  type deliberately.
- Charge/refund symmetry: negating the input negates the output,
  where the business rule requires it.
- The ledger invariant across a sequence of operations, if this code
  updates balances: total debits equal total credits after every
  prefix of the sequence.

## Assumptions

- List them here. Example: amounts arrive already validated to the
  stated range by a named upstream check; exchange rates are inputs,
  and their freshness is someone else's contract.
- Rattle is a research preview with known holes and no security
  audit. A checked proof here is strong evidence, not a production
  guarantee.
