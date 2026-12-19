### API Pagination

Page through a changing collection without skipping, duplicating, or leaking items, and without letting page size become a denial-of-service knob.

> A contract template, not a proof. Adapt the clauses, get the contract approved, then prove or test against it. Inspired by Anthropic's Rattle requires/ensures style; not affiliated with Anthropic.

## Requires

- The collection may change between page requests; the contract states whether the client sees a snapshot or a live view.
- Sort order is total: ties are broken by a unique key so every item has a stable position.
- Caller states maximum page size and which filters and sort keys are allowlisted.

## Ensures

- No skips or duplicates: following cursors to the end yields each matching item exactly once, under the stated snapshot or live-view semantics.
- Cursor integrity: cursors are opaque and tamper-evident; a forged or edited cursor is rejected, never interpreted as an arbitrary offset or filter.
- Bounded pages: page size is clamped to the stated maximum regardless of what the client requests.
- Authorization per item: paging never returns items the subject could not fetch individually, including via crafted cursors or filters.

## Failure modes

- Offset pagination over a mutating list skipping or repeating items.
- Unsigned cursors letting clients jump to arbitrary positions or encode other tenants' filters.
- Unbounded page size or deep offsets forcing expensive scans.
- Sort instability: equal keys ordered differently between pages.
- Count endpoints leaking totals for data the subject cannot see.

## Assumptions

- The datastore can seek by the cursor key efficiently (an index exists).
- Clients treat cursors as opaque and do not construct their own.
- Snapshot semantics, if promised, are actually provided by the store or by versioning.

## What a proof must cover

- Cursor traversal enumerates exactly the matching set, once each, under the stated semantics.
- Every returned item passes the same authorization check as a direct fetch.
- Page size and query cost stay within stated bounds for any client input.
