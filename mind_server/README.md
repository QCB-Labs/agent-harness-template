# Mind server

Independent Python 3.12+ package for T1 through T7: loopback MCP identity, durable observations, proposals and evidence-chain inspection.

Install from this repository at a reviewed, full 40-character commit:

```text
mind-server @ git+https://github.com/QCB-Labs/agent-harness-template.git@<full-commit>#subdirectory=mind_server
```

Copy `config.example.json` to a location owned by the operator, edit it, then run:

```text
mind-server --config <absolute-config-path>
mind-server --config <absolute-config-path> status
```

The config is required. Every key in the example is required; unknown keys fail
validation. Only `127.0.0.1` and `::1` are accepted bind addresses. State paths
resolve against the config file's directory. Keep config, ledgers, install and
state outside the installed package. Both protected external channels must have
`own: false` when configured. An omitted channel uses domain `system` and an
external origin. Other own channels are configured explicitly.

`whoami` reports agent, session, wake and a UTC clock. `observe` accepts exactly
one of `raw` and `bytes_ref` (a lowercase SHA-256 digest), plus an optional domain
list. Large text is stored verbatim as UTF-8 in immutable, hash-named blobs.
Observations, refusals and audit entries use append-only JSONL with schema 4
headers. Success follows flush and fsync. Refusals remain durable with L1 off.
No tool reads the audit or changes existing observations. Layer flags are visible
only in the startup audit and operator status output.

Tests live in `tests/`. Install `.[test]` in a development environment and run
`python -m pytest <package>/tests --basetemp <scratch>/tests`, with TEMP, TMP and
PIP_CACHE_DIR under scratch. The wheel test creates another fresh environment
and uses the official MCP client over HTTP from an unrelated working directory.
The process checker scans both source and tests, and exercises unsafe fixtures.

Before moving an agent's install pin: back up its ledgers, run the new package's
tests against a copy of those ledgers, and record the old/new full commits and
schema version in the agent repository. Unknown ledger versions prevent startup;
this release does not migrate or rewrite any existing ledger.

T4 adds `propose(kind, record)` for percept, episode, belief, impression,
procedure and ruling. Enable L2 in operator config for proposals. Dependencies
must exist; observation citations require delivered or failed status. Card
references preserve `{id, card}`. Origin and observation provenance types flow
through the chain; rulings are decisions with no evidence authority or type.
`inspect(id, depth=1)` folds forward links and walks both directions up to five
hops. `recent_observations(limit=20)` returns this wake's newest observations
with status and 80-character previews. Reads do not update stored records.

Schema versions 1, 2 and 3 are rejected; no migration is provided. The example ingest key
is for fixtures only. The test-only ingress validates channel and source kind
permissions after applying the subagent wrapper. No live capture adapter,
event deduplication, status transitions or sealing is implemented.


T7 adds thread and commitment proposals, contest/supersession relationships,
and L2 tools `resolve`, `thread_close`, and `commitment_close`. The open-matter
resources return at most 50 entries with an omitted count. All ledger queries
use a single reader that folds relationships without editing the record.
Named torn lines are skipped; unnamed malformed lines stop startup with their
file and byte offset. Startup repairs missing derived links and missing audit
coverage once. Links use indexed, typed references with timestamp-independent
IDs. This package does not write torn markers or migrate older ledgers.


T5 adds case-insensitive substring `recall` over observations, L2 cognition and
refusals, with ledger/kind/date filters and explicit scanned/matched counts.
Superseded records need `include_superseded=true`; contested records stay visible.
Proposals are limited by their entire stored JSON representation, including claims.

All memory readers share the operator-configured wake byte allowance in
`state/budget.json`. Recall also shares a wake record allowance. Accounting is
atomic under the store writer lock and survives restarts; unreadable accounting
fails closed and is reported by the operator `status` command. Refusals and
`whoami` are free. The cross-process writer lock remains T8 work.

Answers expose exact `bytes` and `wake_bytes_left`; recall adds `records_left`.
Recent observations and open-matter resources return `{entries, omitted, ...}`.
Inspect reports `left_out` and respects entry/byte caps. Records are never cut;
oversize observations are labels. Inspect also uses labels where its smaller
cap cannot hold a record, as required by BUILD-SPEC section 5. At a nearly spent
wake, inspect may return `record: null` and count the root in `left_out`.
Tool and resource text share the same JSON serializer. It permits trailing JSON
whitespace at digit-width boundaries so self-inclusive byte counts converge.
Association and harness wiring remain future work.

T5 validation (2026-12-08): package 104 passed on Python 3.14 and 3.12
(baseline 91 each); template 1928 passed, 1 skipped, 5 xfailed on Python 3.14.
All 13 new test instances have targeted fail-once evidence in tests/FAIL-ONCE.md.


T6 adds startup canaries in every searchable ledger, with exact-line SHA-256
anchors written atomically to the private install/canaries.json. L3 enables
checking: unreadable, malformed or unanchored ledgers are excluded individually.
Recall reports degraded and failed ledgers for damage in its space or its
links/events dependencies. It never issues absence evidence on a degraded read.
A registered missing ledger is not recreated; restoring it is operator work.
Only a header-plus-canary ledger can recover an interrupted registry write.
Canaries never appear in answers or search counts.

A complete, clean, zero-match L3 recall issues a NULL token for its exact
ledgers/kinds/since/include_superseded space, durably stored in tokens before
return. Absence beliefs require a token issued by this server instance in the
current wake, and may only narrow its space. The server copies the original
search to content.searched, preserving a supplied value as claimed_searched,
and adds the token record as linked evidence. Beliefs built on absence beliefs
retain that evidence chain. Tokens from another instance or wake are refused.

read_blob(observation_id, offset=0, length?) is an L1 reader. It rechecks the
whole file's hash and UTF-8 validity, then returns whole-character byte ranges.
Start advances and end retreats to boundaries; a too-small range expands to
finish the first character. An offset advancing to EOF is bad_range, including
an offset inside the final character. Missing/unreadable files are blob_missing;
hash/UTF-8 failures are blob_damaged and become recallable refusals. The entire
serialized answer fits both the call cap and remaining shared wake bytes,
without charging recall records. Length omitted means as much as fits.


T6 validation (2026-12-08): package 156 passed on Python 3.14 and 3.12
(baseline 104 instances each; one existing 3.12 ordering fixture corrected).
Template: 1928 passed, 1 skipped, 5 xfailed on Python 3.14, unchanged from T5.
All 52 new instances have targeted fail-once evidence: 29 mutation groups,
57 failed executions including repeated checks, with exact source restoration.
See tests/FAIL-ONCE.md; the full run report is SCRATCH/REPORT-68.md.
