### SQL Query Builder

Build database queries from untrusted values so user input can never change the structure of the query.

> A contract template, not a proof. Adapt the clauses, get the contract approved, then prove or test against it. Inspired by Anthropic's Rattle requires/ensures style; not affiliated with Anthropic.

## Requires

- All values originating outside the program are untrusted, including values read back from the database.
- The set of tables, columns, and sort keys a caller may choose from is a fixed allowlist known at build time.
- The database driver supports bound parameters for every value position used.

## Ensures

- Parameterization: every untrusted value reaches the database as a bound parameter, never concatenated into query text.
- Identifier safety: table names, column names, and sort directions come only from the allowlist, never from raw input.
- Wildcard honesty: LIKE patterns escape percent and underscore in user input unless wildcard search is explicitly requested.
- Bounded results: every query carries an explicit limit or is a stated aggregate, so a crafted request cannot force an unbounded scan.

## Failure modes

- String concatenation of values into SQL, the classic injection.
- Dynamic identifiers (ORDER BY column, table name) taken from request parameters.
- Second-order injection: stored values later concatenated into another query.
- LIKE wildcard abuse turning a lookup into a full-table pattern scan.
- Error messages echoing query text or schema details to the caller.

## Assumptions

- The driver and database correctly implement parameter binding for the types used.
- The database account itself is least-privilege, so a builder bug cannot reach unrelated tables.
- Migrations keep the allowlist in sync with the real schema.

## What a proof must cover

- For all inputs, the query structure (parse tree shape) is identical; only bound values vary.
- Every identifier in emitted SQL is a member of the allowlist.
- Escaping of LIKE metacharacters is complete for the database dialect in use.
