# certify example

Bind a contract to its evidence with honest claim statuses:

```sh
rattle-kit certify issue contract.md \
  --evidence tested=test-results.json \
  --evidence fuzzed=fuzz-results.json \
  --claim "tested=parser rejects truncated input" \
  --claim "fuzzed=no crash in 100k hostile inputs" \
  --output certificate.json

rattle-kit certify verify certificate.json   # exit 0 ok, 1 tampered/missing
```

`proved` is refused unless the evidence JSON records
`"proof_checked": true`. Tests never upgrade to proof. The
certificate digest is tamper-evidence, not an identity signature.
