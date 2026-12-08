# Mind server

Independent Python 3.12+ package for T1 through T4: loopback MCP identity, durable observations, proposals and evidence-chain inspection.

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
Observations, refusals and audit entries use append-only JSONL with schema 3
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

Schema versions 1 and 2 are rejected; no migration is provided. The example ingest key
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

All five memory readers share the operator-configured wake byte allowance in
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
No null tokens, canaries, absence claims, association or harness wiring are added.

T5 validation (2026-12-08): package 104 passed on Python 3.14 and 3.12
(baseline 91 each); template 1928 passed, 1 skipped, 5 xfailed on Python 3.14.
All 13 new test instances have targeted fail-once evidence in tests/FAIL-ONCE.md.
