# bench example

Naive byte-loop checksum vs built-in `sum`, same spec, checked for
identical output before any speed is reported:

```sh
rattle-kit bench examples/bench/bench.json
rattle-kit bench examples/bench/bench.json --json
```

To benchmark a compiled implementation (a Rattle binary, a Rust
reference, anything) against another, use `command` entries with a
`{size}` placeholder; stdout is the output that must match:

```json
{"name": "rattle", "command": ["./parser", "--size", "{size}"]}
```

Only run bench configs you trust: commands execute with your
privileges. Timings are this machine, this moment; quote medians,
not best runs, and never quote speed for a run whose outputs
differed.
