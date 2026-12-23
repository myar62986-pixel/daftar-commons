# Security / الأمان

- Lessons are plain text. Daftar Commons never executes lesson content.
- The privacy guard rejects lessons that look like they contain API keys,
  tokens, passwords or private keys, but it is a safety net, not a
  guarantee — always review a lesson before sharing it.
- The HTTP API binds to `127.0.0.1` by default. If you expose it beyond
  your machine, set `DAFTAR_TOKEN` so writes require a bearer token, and
  put it behind HTTPS.
- Imported bundles are hash-checked for tampering, and imported vote
  counts are capped. A bundle can still contain wrong lessons; trust
  scores and flags exist for exactly that reason.
- Report vulnerabilities privately through GitHub Security Advisories on
  this repository instead of a public issue.
