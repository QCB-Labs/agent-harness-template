# Mind server

Independent Python 3.12+ package for T1 through T11 (excluding T9b and T10): loopback MCP identity, durable observations, proposals and evidence-chain inspection.

Install from this repository at a reviewed, full 40-character commit:

```text
mind-server @ git+https://github.com/QCB-Labs/agent-harness-template.git@<full-commit>#subdirectory=mind_server
```

Copy `config.example.json` to a location owned by the operator, edit it, then run:

```text
mind-server --config <absolute-config-path>
mind-server --config <absolute-config-path> status
```

The config is required. The example supplies required settings and optional capture defaults; unknown keys fail
validation. Only `127.0.0.1` and `::1` are accepted bind addresses. State paths
resolve against the config file's directory. Keep config, ledgers, install and
state outside the installed package. Both protected external channels must have
`own: false` when configured. An omitted channel uses domain `system` and an
external origin. Other own channels are configured explicitly.

`whoami` reports agent, session, wake, a UTC clock and the cached wake-check result. `observe` accepts exactly
one of `raw` and `bytes_ref` (a lowercase SHA-256 digest), plus an optional domain
list. Large text is stored verbatim as UTF-8 in immutable, hash-named blobs.
Observations, refusals and audit entries use append-only JSONL with schema 8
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

Schema versions 1 through 6 are rejected; no migration is provided. The example
ingest permissions are for fixtures only. Authenticated ingress validates channel
and source-kind permissions after applying the subagent wrapper. T9a supplies
server capture; no live client adapter is included.


T7 adds thread and commitment proposals, contest/supersession relationships,
and L2 tools `resolve`, `thread_close`, and `commitment_close`. The open-matter
resources return at most 50 entries with an omitted count. All ledger queries
use a single reader that folds relationships without editing the record.
Torn ranges are skipped only after their exact lengths and SHA-256 hashes match.
Malformed middle lines enter integrity-fail mode; T9a repairs eligible tails. Startup repairs missing derived links and missing audit
coverage once. Links use indexed, typed references with timestamp-independent
IDs. T9a writes torn markers; older ledgers are never migrated.


T5 adds case-insensitive substring `recall` over observations, L2 cognition and
refusals, with ledger/kind/date filters and explicit scanned/matched counts.
Superseded records need `include_superseded=true`; contested records stay visible.
Proposals are limited by their entire stored JSON representation, including claims.

All memory readers share the operator-configured wake byte allowance in
`state/budget.json`. Recall also shares a wake record allowance. Accounting is
atomic under the store writer lock and survives restarts; unreadable accounting
fails closed and is reported by the operator `status` command. Refusals and
`whoami` are free. The lifetime OS writer lock is independent of byte accounting.

Answers expose exact `bytes` and `wake_bytes_left`; recall adds `records_left`.
Recent observations and open-matter resources return `{entries, omitted, ...}`.
Inspect reports `left_out` and respects entry/byte caps. Records are never cut;
oversize observations are labels. Inspect also uses labels where its smaller
cap cannot hold a record, as required by BUILD-SPEC section 5. At a nearly spent
wake, inspect may return `record: null` and count the root in `left_out`.
Tool and resource text share the same JSON serializer. It permits trailing JSON
whitespace at digit-width boundaries so self-inclusive byte counts converge.
Harness wiring remains future work.

T5 validation (2026-12-08): package 104 passed on Python 3.14 and 3.12
(baseline 91 each); template 1928 passed, 1 skipped, 5 xfailed on Python 3.14.
All 13 new test instances have targeted fail-once evidence in tests/FAIL-ONCE.md.


T6 adds startup canaries in every searchable ledger, with exact-line SHA-256
anchors written atomically to the private install/canaries.json. L3 enables recall checking: unreadable, malformed or unanchored ledgers are excluded individually.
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


T8 adds wake integrity and sealing, independent of L1?L3. The server holds an OS
lock on `<ledgers>/<agent>/.writer.lock` for its lifetime; another server or a
writing operator command using the same ledgers refuses, even with a different
state path. The OS releases the lock on process death. In-process appends remain
serialized. Schema 8 is required; this release provides no migration.

Set `foundation.path` to an operator-owned UTF-8 identity file (relative paths
resolve beside config). Only a genuine first install pins its raw-byte SHA-256
and writes the installed marker. Later missing/changed/unreadable bytes, invalid
UTF-8, changed paths, or missing/invalid pins are findings, never automatic
re-pins. `mind://foundation` returns text, current hash, pin metadata, matches and
error, subject to the shared byte budget. Explicit operator re-pinning takes the
same writer lock:

```text
mind-server --config <absolute-config-path> pin-foundation
mind-server --config <absolute-config-path> accept-findings
```

`seal(keep, learned, not_owed, checked?, emergency?)` runs the capture drain
(`capture: unavailable` when no sweeper is configured), promotes keep items through propose, checkpoints every
JSONL ledger except manifests, then appends its seal observation. Closing words
are stored in both manifest and observation. `NONE` requires a nonempty checked
description. A refused keep leaves already-landed records intact and the wake
unsealed; the single seal audit includes their IDs and links. A persisted manifest
prevents a second seal for that wake. Checkpoints pin exact byte offsets, prefix
hashes, canary anchors, the current foundation hash and the exact previous
manifest line's hash, including its newline. Later writes belong to the next
checkpoint. Manifests have headers and no canary; audit remains checkpointed.

Startup locks first and checks raw manifest/prefix bytes before parsing or
recovery. Parsing failures, missing required write ledgers (observations,
manifests, audit), and failed required canaries enter integrity-fail mode: no
ledger writes or recreation, state-only integrity findings, and only whoami is
served. Repair or restore and restart. Header-only audit and manifests ledgers
are initialized on a fresh install so later absence is detectable. T6's clean
header-plus-canary interrupted registration remains repairable; a missing anchor
for an observation ledger containing records fails closed.

The first whoami verifies integrity, foundation and unsealed wakes in that order,
then recovers only after verification. A dangling manifest supplies the original
closing words for its recovered seal, including after a same-wake restart.
Older wakes without a manifest receive an emergency checkpoint and seal. The
recovered observation's author is the current session and recovered_in is the
current wake. Findings and recovery are cached until restart. Internal seal and
wake-check observations use direct_observation provenance, delivered status,
server route and external_origin false, irrespective of layer/channel flags.

Integrity damage blocks recovery until the operator accepts the exact findings
and full current ledger fingerprints. Changed bytes or findings invalidate that
acceptance. Accepted findings remain visible with status accepted; the next
checkpoint records its acceptance filename as the new baseline. Historical
accepted chain findings remain visible only while the anchored manifest prefix
still matches. Required write-ledger failure still requires restoration.
`mind://manifest` returns the latest manifest and this wake's cached check (null
before the first whoami), under the same resource byte allowance.

T8 validation (2026-12-08): package 201 passed on Python 3.14 and
3.12, versus 156 each at Step 0. Template: 1928 passed, 1 skipped, 5 xfailed on Python 3.14.
All 45 new test instances have fail-once evidence in tests/FAIL-ONCE.md: 29
production mutation groups plus three observed edge failures, with relevant
mutation rechecks and byte-for-byte source restoration. No capture, sweep,
status-transition writer, adapter, backup or probe isolation was added.


T9a adds server-side capture on the same loopback HTTP server. `POST /ingest`
and `POST /wake` are custom routes, never MCP tools. Configure a named key's
`ingest.keys.<name>.channels`, `source_kinds`, and optional `can: ["wake"]`, then
create its bearer credential with the operator command:

```text
mind-server --config <absolute-config-path> add-ingest-key <name>
```

The command prints one random 32-byte credential and persists only its SHA-256
in `install/ingest-keys.json`. Send it in `Authorization: Bearer <key>`; never
place the credential in the request body. Unauthenticated requests receive 401
and audit only. Authenticated permission/self-capture refusals receive 403;
other schema/transition refusals receive 400, with refusal and audit records.
Integrity-fail requests receive 503 with no writes. `tool:mind.*` is excluded.
`memory_tools` lists tool names such as `harness.recall`; their channels are
always external and cannot be configured `own: true`.

Ingest accepts channel, source, event `{client, conversation, call, part}`,
status, route, exactly one of raw/bytes_ref (neither for missing_result), and
optional cards/step. It returns `{id, outcome}`. Event identity is separate from
payload identity; canonical JSON hashes omit the top-level observation_id,
while text hashes omit only a complete final observation-id line. Duplicates
reuse IDs, differing payloads become variants with independent statuses, and
status changes append internal records. Queries fold statuses without exposing
or counting those records. A missing_result placeholder is never citable; a
later result records resolves and advances its placeholder status. Startup
finishes that derivable second append if a crash interrupted it.

Wake registration accepts `{wake, conversation, client, transcript}` and writes
`state/wakes.json` atomically. `capture.sweeper` is `none` (default) or `fixture`;
`capture.transcripts` resolves beside config. The fixture reader consumes complete
JSONL steps from each registered conversation's cursor, ignores mind calls and
capture.ignore_tools, and stops before the first mind.seal. Source kinds come
from capture.source_kinds by tool (site by default; memory tools use self).
Cursors advance only after durable ingestion. Missing files and reader failures
are audited gaps. Partial final lines wait for another pass. This reader is a
test interface; the Antigravity reader and hook are T9b.

Seal waits for authenticated HTTP captures already in flight, sweeps its wake,
and marks remaining generated observations unconfirmed. Checkpoint-window
counts derive from ledger/status/audit records, including duplicates, variants,
late arrivals, late confirmations and gaps. Gaps make capture incomplete;
without a configured sweeper it remains unavailable. Recovered unsealed wakes
sweep their own registered conversations. Drained counts are also retained in
the manifest so recovery after a manifest-only crash preserves its completed
checkpoint figures.

Startup repairs only trailing unparseable/empty runs past the latest manifest
offset, after nonblocking byte/canary checks. It atomically preserves fragments
under state/torn, adds a separator if needed, and appends one ranges-based torn
record. Each phase is repeatable; no bytes are truncated. Middle corruption,
pre-offset damage, mismatching declarations, manifests tails and blocking T8
findings remain operator integrity failures.


T9a validation (2026-12-08): package277 passed on Python3.14 and3.12,
versus201 on each at Step0 (+76). The template suite ran once on3.14:
1928 passed,1 skipped,5 xfailed, unchanged from T8. All76 new instances have
fail-once evidence, including isolated production mutations and observed edge
regressions; see tests/FAIL-ONCE.md and SCRATCH/REPORT-70.md. No live capture
client, hook, Antigravity transcript reader, T10+ work, push or merge is included.


T11 adds `link(from, to, type, reason)` and `associate(id, rels?, depth=2)`.
Both require L2. Link types are `about`, `from`, `serves`, and `cites`.
`from` permits commitment to thread; `serves` permits thread/commitment to
thread/commitment/ruling; the other two permit any visible record endpoints.
Internal status, token, canary, torn, manifest, audit and link rows cannot be
endpoints. Self links are refused. A reason is required. Identity depends on
from/to/type, with null card/index; repeats return `duplicate: true` without
appending a link. A commitment citing a thread also gets a server-written
`from` link, repaired at startup after an interrupted write.

Associate walks typed links in both directions, excluding superseded records
entirely. Depth is 1–3. First-hop strength is 1.0, then 0.5 and 0.25.
The best path is shortest, then the smallest sequence of link IDs; its last
edge supplies type, reason and direction (`outgoing` or `incoming` relative
to that step). Path includes the root. Labels rank by strength, newest at,
then ascending ID. Accessibility is not built and is not read. The answer is
`{from, labels, left_out, bytes, wake_bytes_left}`. Each label includes ID,
kind, at, lifecycle, type, direction, hops, strength, reason, path and an
80-character preview. Inspect supplies full records.

`limits.associate_entries` defaults to 20 at every depth. The same call byte
cap and wake byte allowance as other readers apply; associate does not consume
recall's record allowance. Retrieval changes only the audit and budget state.
Typed links are never evidence: inspect/used_in, provenance and origin walks,
and evidence-link recovery use only derived_from. Schema 6 is refused; there
are no migrations or live-ledger changes in this ticket.

T11 validation (2026-12-08): package 356 passed on Python 3.14 and 3.12
(baseline 277 each, +79). Template suite on Python 3.14: 1928 passed,
1 skipped, 5 xfailed, unchanged. All 79 new instances have isolated
fail-once evidence listed in tests/FAIL-ONCE.md. The report and detailed
logs are in the operator's scratch-brief71 directory. No live deployment.
## Offline operator commands (T13)

Stop the server before these commands. Every command takes the ledger writer
lock; verification and restore also lock the backup's ledger folder. They are
operator commands, never model tools. The offline checker does not start a
Store, repair torn lines, recover wakes, or create state files. Read operations
may create only the writer lock and its parent directory.

```text
mind-server --config <config.json> check
mind-server --config <config.json> gaps [--since <UTC>]
mind-server --config <config.json> status
mind-server --config <config.json> backup <destination> [--accept-findings]
mind-server --config <config.json> verify-backup <backup-folder>
mind-server --config <config.json> restore <backup-folder> <empty-target> [--accept-findings]
```

`check` reports integrity findings before foundation and unsealed wakes. A wake
with records but no manifest is unsealed; the configured current wake is `open`
instead of a finding. Exit status is 0 on success, 1 on findings. `gaps` shows
manifest drain figures newest first and uses `unavailable` for absent figures.
`status` includes layers, budget, ledger/blob sizes, free disk bytes, the latest
manifest wake/time and unsealed count. Below `limits.disk_warn_bytes` (default
1,000,000,000), it warns and exits 2. Command errors also exit 2.

Backups are **plain, unencrypted copies**. Protect their destination. Optional
`backup.default_dir` supplies the destination when omitted; relative config
paths resolve against the config directory. Backup publication uses a temporary
directory and a final rename. Destination/source tree overlaps are refused.
Each timestamped backup contains `ledgers/<agent>/` including audit and blobs,
`install/` including canaries, pin, marker and ingest-key hashes, `state/`,
`config.json`, `foundation/<filename>` and `backup.json` with SHA-256 inventory,
source check and external client transcript references. Writer locks and client
transcripts are excluded. Symbolic links are refused.

`verify-backup` checks missing, extra and changed files, then checks the copied
store offline. It exits 1 on mismatches or findings. Source integrity findings
block backup unless explicitly accepted. A backup made with `--accept-findings`
requires that flag again on restore, even if its source check passed.

Restore verifies first and never replaces a nonempty or overlapping target.
It rewrites only the three store paths and foundation path in config, and the
foundation pin's path; ledger bytes and pinned hashes stay unchanged. Every
rewrite and the final offline check are recorded in `state/restore.json`, with
the original `backup.json` beside it. Client reference strings stay unchanged.
Daily/before-change scheduling and deployment rollback belong to T12.

## Review fixes (schema 8)

Schema 7 is refused; there is no migration or live deployment. Findings acceptance
binds the exact findings and ledger prefixes, blob inventory, canary registry,
foundation pin and manifest anchor before startup writes. Historical `accepted`
metadata is never authorization. Each checkpoint publishes an atomic
`state/manifest-anchor.json` after syncing its manifest. The two permitted
one-checkpoint crash windows are repaired once and audited at startup.

MCP HTTP requires an agent-signed login. The operator runs
`mind-server --config <config.json> register-agent-key <base64-public-key>`;
replacement requires `--replace`. The server stores only this public key.
POST `/session/challenge`, then POST `/session/open` with the challenge and an
Ed25519 signature over the UTF-8 string
`mind-server.session.v1:<agent>:<server_id>:<challenge>`. Use the returned token
as `Authorization: Bearer <session>` on every MCP request. All base64 is strict,
canonical and padded. Challenges expire after 60 seconds; sessions after
`auth.session_seconds` (default 7200). There are at most 16 pending challenges
and eight live sessions. Login bodies are capped at 4096 bytes. A transport
session stays bound to its opening token. Ingest credentials and MCP sessions
are separate. Restoring a backup generates a new server ID.

Hard integrity mode permits only whoami and no ledger writes. Soft mode permits
reads and their audit entries, but no writing tools, captures or null tokens.
The wake allowance continues to be charged in memory during soft mode.
Every verification updates the gate. Seal text is external model text without
factual authority. Referenced blobs are verified by startup, check, backup and
restore; new blobs are synced and published exclusively, preserving corrupt old
files in `state/torn-blobs/`.

Ledger append/flush/fsync failure latches the writer and records
`state/unhealthy.json` best effort. Further writes and ingest refuse; whoami and
offline status expose writer health. Recovery must pass and every ledger must
be fsynced before a restart clears the latch. Login still works in memory in
hard mode or with an unhealthy writer. Audit logs store session hashes, never
session tokens; authentication refusals are rate limited and suppressed counts
appear in whoami.

All tool, resource and ingest/wake answers obey the answer byte cap. Refusal
reasons have at most 300 characters and schema errors show location and expected
type, never the submitted value. Large write receipts retain an ID prefix,
count and left_out; the audit retains every committed ID. Transcript cursors
include a consumed-prefix hash. Replacement records a gap, resets the cursor
and sweeps again; terminal-event replays are counted without refusal. The gap
makes capture incomplete at the next checkpoint.
