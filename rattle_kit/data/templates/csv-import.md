### CSV Import

Import spreadsheet data from untrusted files without formula injection, silent corruption, or partial writes.

> A contract template, not a proof. Adapt the clauses, get the contract approved, then prove or test against it. Inspired by Anthropic's Rattle requires/ensures style; not affiliated with Anthropic.

## Requires

- The file is attacker-controlled: encoding, delimiters, quoting, and cell contents are all untrusted.
- Caller states maximum rows, maximum columns, maximum cell length, and the expected schema with types per column.
- Imported values will later be viewed in spreadsheet software and in the application, both of which must be safe.

## Ensures

- Formula neutralization: cells beginning with =, +, -, @, tab, or carriage return are stored or exported so spreadsheet software cannot execute them as formulas.
- Schema honesty: every row is validated against the schema; invalid rows are reported with row numbers, never silently coerced, truncated, or dropped.
- Atomicity choice is explicit: either the whole import applies or none of it does, or partial application is reported row by row; never an unreported middle state.
- Bounded work: row, column, and cell limits are enforced while streaming, and decompression or encoding expansion cannot bypass them.

## Failure modes

- CSV formula injection executing when staff open an export.
- Encoding confusion (UTF-16, BOM tricks) smuggling delimiters or formulas past checks.
- Silent type coercion: leading zeros stripped from ids, long numbers rounded, dates reinterpreted.
- Partial import leaving the dataset in a state nobody can reconstruct.
- Oversized files or pathological quoting exhausting memory.

## Assumptions

- Downstream spreadsheet software honours the neutralization convention used.
- The schema reflects what the business actually accepts; this contract enforces it, not judges it.
- Duplicate handling (skip, update, or reject) is stated by the caller before import.

## What a proof must cover

- No stored or exported cell can be interpreted as a formula by spreadsheet software.
- Every input row is accounted for: imported, or reported invalid with its row number.
- Limits hold for any input encoding or quoting trick.

## Depends on

- lemma:untrusted-parser - imported files are attacker-controlled bytes
- lemma:effects-boundary - partial writes are effects and must be declared
