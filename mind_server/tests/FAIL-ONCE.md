# Fail-once evidence

Executed on Python 3.14. Each mutation was applied, its test group run, and the original file restored in a finally block. All parameter instances failed; none passed or errored during setup. Detailed logs and the runner are in the operator scratch directory, outside the repository.

| Test group | Deliberate break | Result |
|---|---|---|
| `test_config.py::test_paths_and_strict_config` | `extra='forbid' -> extra='ignore'` | 1 failed, exit 1 |
| `test_config.py::test_external_channels_cannot_be_own` | `if name in self.channels and self.channels[name].own: -> if False:` | 2 failed, exit 1 |
| `test_server.py::test_nonloopback` | `host: Literal['127.0.0.1', '::1'] -> host: str` | 4 failed, exit 1 |
| `test_server.py::test_identity_clock_and_hidden_flags` | `'clock': utc_now() -> 'clock': 'not a clock'` | 1 failed, exit 1 |
| `test_server.py::test_operator_status` | `{'layers': config.layers.model_dump()} -> {'layers': {}}` | 1 failed, exit 1 |
| `test_server.py::test_installed_wheel_http` | `'agent': self.config.agent -> 'agent': 'broken'` | 1 failed, exit 1 |
| `test_store.py::test_claimed_fields_and_id` | `'claimed_' + key if key in SERVER_FIELDS -> 'ignored_' + key if key in SERVER_FIELDS` | 1 failed, exit 1 |
| `test_store.py::test_reserved_field` | `if any(key.startswith('claimed_') for key in caller): -> if False:` | 1 failed, exit 1 |
| `test_store.py::test_collision_no_change` | `if any(json.loads(line).get('id') == identifier for line in stream): -> if False:` | 1 failed, exit 1 |
| `test_store.py::test_unknown_header` | `header.get('schema_version') != 1 -> False` | 1 failed, exit 1 |
| `test_store.py::test_append_only_random` | `path.open('ab') -> path.open('wb')` | 1 failed, exit 1 |
| `test_store.py::test_durable_before_return` | `os.fsync(stream.fileno()) -> pass # broken durability` | 1 failed, exit 1 |
| `test_store.py::test_one_audit_per_call_and_private` | `'output': result, 'landed' -> 'output': {}, 'landed'` | 1 failed, exit 1 |
| `test_observations.py::test_defaults_immutable_audit` | `'derived_from': [] -> 'derived_from': ['broken']` | 1 failed, exit 1 |
| `test_observations.py::test_extra_tool_fields` | `tool.inputSchema['additionalProperties'] = False -> tool.inputSchema['additionalProperties'] = True` | 7 failed, exit 1 |
| `test_observations.py::test_ingest_cannot_set_trusted_fields` | `domain=None, event=None): -> domain=None, event=None, **forged):` | 3 failed, exit 1 |
| `test_observations.py::test_channels_event_and_domain` | `'event': event -> 'event': None` | 1 failed, exit 1 |
| `test_observations.py::test_inline_boundary_and_blob_reuse` | `len(data) <= config.limits.max_inline_bytes -> len(data) < config.limits.max_inline_bytes` | 1 failed, exit 1 |
| `test_observations.py::test_invalid_tool_types` | `Refused('schema', error.message) -> Refused('broken', error.message)` | 6 failed, exit 1 |
| `test_observations.py::test_bad_digest_schema` | `pattern=r'^[0-9a-f]{64}$' -> pattern=r'.*'` | 4 failed, exit 1 |
| `test_observations.py::test_missing_mismatch_and_escape` | `raise Refused('invalid_blob', 'Blob must exist and match its SHA-256 digest.') -> raise Refused('broken', 'broken')` | 1 failed, exit 1 |
| `test_observations.py::test_content_choice` | `raise Refused('content_choice', -> raise Refused('broken',` | 2 failed, exit 1 |
| `test_observations.py::test_layer_off_still_refuses_durably` | `if not config.layers.L1: -> if False:` | 1 failed, exit 1 |
| `test_processes.py::test_package_process_stdin` | `import json -> import json if False: __import__('subprocess') if False: subprocess.run(['unsafe'])` | 1 failed, exit 1 |
| `test_processes.py::test_unsafe_fixture_is_flagged` | `return sorted(failures) -> return []` | 1 failed, exit 1 |
| `test_processes.py::test_safe_calls_and_empty_package` | `return sorted(failures) -> return [(1, 'broken')]` | 1 failed, exit 1 |

Total: 26 test groups, 47 parameter instances deliberately failed. The initial attempt with a missing temporary parent directory was discarded; these results come from the corrected run.

The process-check mutation inserts an unreachable unsafe launch into package source; it is detected statically and never executed. Production source contains no process launches.


## Brief 65: T4 fail-once (Python 3.14)

Each production mutation ran its named test group, then original bytes were restored in a finally block. Every parameter instance failed, with no passing instances or setup errors. Logs and runner are in scratch-brief65.

| Test | Deliberate break | Result |
|---|---|---|
| `test_version_one_refused` | store.py: `!= 2` ? `!= 1` | 1 failed in 1.02s |
| `test_ingest_permissions` | observations.py: `Refused('ingest_not_allowed'` ? `Refused('broken'` | 3 failed in 1.10s |
| `test_effective_subagent_and_cards` | observations.py: `source['kind'] = 'subagent'` ? `source['kind'] = 'self'` | 1 failed in 1.05s |
| `test_chain_and_claims` | proposals.py: `carried_types=sorted({r['provenance']['type'] for r in roots})` ? `carried_types=[]` | 1 failed in 1.24s |
| `test_proposal_refusals` | proposals.py: `Refused('schema'` ? `Refused('broken'`, `Refused('reserved_field'` ? `Refused('broken'`, `Refused('not_built'` ? `Refused('broken'`, `Refused('unknown_record'` ? `Refused('broken'`, `Refused('no_chain'` ? `Refused('broken'`, `Refused('operator_ruling_unsigned'` ? `Refused('broken'`; server.py: `Refused('schema', error.message)` ? `Refused('broken', error.message)` | 12 failed in 1.92s |
| `test_delivery_and_card_gate` | proposals.py: `Refused('not_delivered'` ? `Refused('broken'`, `Refused('card_not_in_observation'` ? `Refused('broken'` | 5 failed in 1.74s |
| `test_ruling_and_layer_and_direct_chain` | proposals.py: `Refused('layer_disabled'` ? `Refused('broken'` | 1 failed in 1.00s |
| `test_inspect_branching` | queries.py: `if key in seen:` ? `if False:` | 1 failed in 1.20s |
| `test_inspect_refusals` | queries.py: `Refused('bad_depth'` ? `Refused('broken'`, `Refused('unknown_record'` ? `Refused('broken'` | 3 failed in 1.21s |
| `test_recent_wake_order_preview_and_limit` | queries.py: `current[:limit]` ? `current[:0]` | 1 failed in 1.28s |
| `test_union_duplicate_links_and_durability` | proposals.py: `timedelta(microseconds=index)` ? `timedelta(microseconds=0)` | 1 failed in 1.15s |

Total: 11 groups, 30 parameter instances. Initial version-test mutation passed because an unrelated version-2 audit header masked the defect; fixture isolated and all groups rerun. A runner summary check initially matched the word error in source excerpts; corrected to inspect only the pytest summary. Neither rejected run is counted.

T4 final protocol check: `test_protocol_array_and_refusals` deliberately failed (1 failed, exit 1) with the explicit transport registration disabled. Restored and passed via the official in-process MCP client. Evidence: scratch-brief65/mutation-11.log. Final T4 total: 12 groups, 31 parameter instances.


## T7 / Brief 66

All 13 new test instances failed deliberately, in 11 mutation groups. The
runner restores original source bytes in finally blocks. Evidence and the
runner are in scratch-brief66/mutate.py and mutation-<group>.log.

| Tests | Mutation group |
|---|---|
| test_torn_and_later_write | torn: ignore torn markers |
| test_unnamed_bad_startup | bad: silently skip malformed lines |
| test_link_identity | identity: omit index from hash |
| test_fold_order; test_final_supersession (2 instances) | fold: disable superseded state |
| test_version_two | version: accept schema 2 |
| test_recovery | recovery: disable recovery |
| test_contest_resolve | contest: disable contest pairs |
| test_matter_validation | matter: corrupt no_default refusal |
| test_closing_matters | closure: corrupt no_evidence refusal |
| test_resources_order_and_cap | resources: empty capped results |
| test_proposal_contests_transport_and_durability | transport: corrupt resolve action |

torn: 1 failed, 12 deselected in 0.29s
bad: 1 failed, 12 deselected in 0.27s
identity: 1 failed, 12 deselected in 0.25s
fold: 3 failed, 10 deselected in 0.49s
version: 1 failed, 12 deselected in 0.26s
recovery: 1 failed, 12 deselected in 0.53s
contest: 1 failed, 12 deselected in 0.42s
matter: 1 failed, 12 deselected in 1.07s
closure: 1 failed, 12 deselected in 1.16s
resources: 1 failed, 12 deselected in 2.07s
transport: 1 failed, 12 deselected in 1.35s

An initial runner attempt stopped on CRLF matching in the recovery mutation;
source bytes were restored. A resolve-action mutation initially passed the
transport test because it checked the remaining contest but not the loser.
The loser assertion was added; every group was rerun and failed as above.


## Brief 67 / T5

Every new test instance was run against a targeted mutation and failed with
pytest exit 1 (one failed, no setup errors). Runner: SCRATCH/mutate67.py;
individual evidence: SCRATCH/mutation-<group>.log. Source bytes are restored
in finally blocks. No production or test subprocess inherits server stdin;
the runner supplies stdin=DEVNULL.

test_recall_filters: search — 1 failed.
test_write_size: write — 1 failed.
test_startup_byte_rules[answer_bytes-19999]: startup-answer — 1 failed.
test_startup_byte_rules[wake_bytes-19999]: startup-wake — 1 failed.
test_recall_bytes_labels_and_blobs: labels — 1 failed.
test_shared_wake_and_transport: shared — 1 failed.
test_little_left_and_record_count: records — 1 failed.
test_resource_refusal_and_unreadable: resource — 1 failed.
test_restart_and_new_wake: restart — 1 failed.
test_budget_write_failure: write-failure — 1 failed.
test_inspect_caps: inspect — 1 failed.
test_budget_lock: lock — 1 failed.
test_byte_fixed_point_boundaries: fixedpoint — 1 failed.

The lock mutation removes the wake transaction lock; the test checks ownership
at allowance read, packing and accounting write, as well as concurrent totals.
The fixed-point mutation removes JSON whitespace padding at digit boundaries.


## Brief 68 / T6

All 52 new test instances failed under targeted production regressions: 29 groups, 57 failed executions (five repeated instances exercise additional checks), no setup errors. Each run exited 1. Source bytes were restored in finally blocks; the SCRATCH runner supplies stdin=DEVNULL. Evidence: SCRATCH/mutate68.py, mutations-summary.txt and mutation-<group>.log/.xml. A final registry-I/O run corrected a runner newline-matching issue before the test was invoked; that rejected runner attempt is not proof.

Groups and failures:

```text
creation: 1 failed; mind_server/tests/test_t6_canaries.py::test_creation_and_hidden
repair-clean: 1 failed; mind_server/tests/test_t6_canaries.py::test_registry_crash[False]
repair-dirty: 1 failed; mind_server/tests/test_t6_canaries.py::test_registry_crash[True]
missing-report: 1 failed; mind_server/tests/test_t6_canaries.py::test_missing_registered
registry-report: 1 failed; mind_server/tests/test_t6_canaries.py::test_unreadable_registry
old-version: 1 failed; mind_server/tests/test_t6_canaries.py::test_version_three
scan-count: 1 failed; mind_server/tests/test_t6_tokens.py::test_deleted_record_count
damaged-scan: 4 failed; mind_server/tests/test_t6_tokens.py::test_damaged_scan
folding: 4 failed; mind_server/tests/test_t6_tokens.py::test_folding_damage
l3-token: 1 failed; mind_server/tests/test_t6_tokens.py::test_exact_token_and_durability
token-write: 1 failed; mind_server/tests/test_t6_tokens.py::test_token_write_failure
io: 1 failed; mind_server/tests/test_t6_tokens.py::test_l3_off_and_io_failure
token-validity: 4 failed; mind_server/tests/test_t6_absence.py::test_invalid_token
space: 13 failed; mind_server/tests/test_t6_absence.py::test_widened_space
token-root: 1 failed; mind_server/tests/test_t6_absence.py::test_absence_root_and_narrowing
model-evidence: 1 failed; mind_server/tests/test_t6_absence.py::test_absence_other_evidence
unrestricted: 1 failed; mind_server/tests/test_t6_absence.py::test_unrestricted_token
utf8-round: 1 failed; mind_server/tests/test_t6_blobs.py::test_blob_ranges
bad-range: 6 failed; mind_server/tests/test_t6_blobs.py::test_blob_bad_range
missing-blob: 2 failed; mind_server/tests/test_t6_blobs.py::test_blob_damage[missing], mind_server/tests/test_t6_blobs.py::test_blob_damage[unreadable]
damaged-blob: 2 failed; mind_server/tests/test_t6_blobs.py::test_blob_damage[changed], mind_server/tests/test_t6_blobs.py::test_blob_damage[invalid_utf8]
blob-kind: 1 failed; mind_server/tests/test_t6_blobs.py::test_blob_kind_and_layer
blob-cap: 1 failed; mind_server/tests/test_t6_blobs.py::test_blob_cap_and_shared_accounting
blob-charge: 1 failed; mind_server/tests/test_t6_blobs.py::test_blob_cap_and_shared_accounting
hidden: 1 failed; mind_server/tests/test_t6_blobs.py::test_canaries_hidden_in_all_readers
token-audit: 1 failed; mind_server/tests/test_t6_tokens.py::test_exact_token_and_durability
registered-recreate: 1 failed; mind_server/tests/test_t6_canaries.py::test_missing_registered
registry-io: 1 failed; mind_server/tests/test_t6_canaries.py::test_unreadable_registry
header-shape: 1 failed; mind_server/tests/test_t6_tokens.py::test_damaged_scan[line]
```

Every new instance covered:

```text
mind_server.tests.test_t6_absence::test_absence_other_evidence
mind_server.tests.test_t6_absence::test_absence_root_and_narrowing
mind_server.tests.test_t6_absence::test_invalid_token[missing]
mind_server.tests.test_t6_absence::test_invalid_token[server]
mind_server.tests.test_t6_absence::test_invalid_token[unknown]
mind_server.tests.test_t6_absence::test_invalid_token[wake]
mind_server.tests.test_t6_absence::test_unrestricted_token
mind_server.tests.test_t6_absence::test_widened_space[None]
mind_server.tests.test_t6_absence::test_widened_space[changes0]
mind_server.tests.test_t6_absence::test_widened_space[changes10]
mind_server.tests.test_t6_absence::test_widened_space[changes12]
mind_server.tests.test_t6_absence::test_widened_space[changes1]
mind_server.tests.test_t6_absence::test_widened_space[changes2]
mind_server.tests.test_t6_absence::test_widened_space[changes3]
mind_server.tests.test_t6_absence::test_widened_space[changes4]
mind_server.tests.test_t6_absence::test_widened_space[changes5]
mind_server.tests.test_t6_absence::test_widened_space[changes6]
mind_server.tests.test_t6_absence::test_widened_space[changes7]
mind_server.tests.test_t6_absence::test_widened_space[changes8]
mind_server.tests.test_t6_absence::test_widened_space[changes9]
mind_server.tests.test_t6_blobs::test_blob_bad_range[args0]
mind_server.tests.test_t6_blobs::test_blob_bad_range[args1]
mind_server.tests.test_t6_blobs::test_blob_bad_range[args2]
mind_server.tests.test_t6_blobs::test_blob_bad_range[args3]
mind_server.tests.test_t6_blobs::test_blob_bad_range[args4]
mind_server.tests.test_t6_blobs::test_blob_bad_range[args5]
mind_server.tests.test_t6_blobs::test_blob_cap_and_shared_accounting
mind_server.tests.test_t6_blobs::test_blob_damage[changed]
mind_server.tests.test_t6_blobs::test_blob_damage[invalid_utf8]
mind_server.tests.test_t6_blobs::test_blob_damage[missing]
mind_server.tests.test_t6_blobs::test_blob_damage[unreadable]
mind_server.tests.test_t6_blobs::test_blob_kind_and_layer
mind_server.tests.test_t6_blobs::test_blob_ranges
mind_server.tests.test_t6_blobs::test_canaries_hidden_in_all_readers
mind_server.tests.test_t6_canaries::test_creation_and_hidden
mind_server.tests.test_t6_canaries::test_missing_registered
mind_server.tests.test_t6_canaries::test_registry_crash[False]
mind_server.tests.test_t6_canaries::test_registry_crash[True]
mind_server.tests.test_t6_canaries::test_unreadable_registry
mind_server.tests.test_t6_canaries::test_version_three
mind_server.tests.test_t6_tokens::test_damaged_scan[change_canary]
mind_server.tests.test_t6_tokens::test_damaged_scan[line]
mind_server.tests.test_t6_tokens::test_damaged_scan[missing]
mind_server.tests.test_t6_tokens::test_damaged_scan[remove_canary]
mind_server.tests.test_t6_tokens::test_deleted_record_count
mind_server.tests.test_t6_tokens::test_exact_token_and_durability
mind_server.tests.test_t6_tokens::test_folding_damage[False-events]
mind_server.tests.test_t6_tokens::test_folding_damage[False-links]
mind_server.tests.test_t6_tokens::test_folding_damage[True-events]
mind_server.tests.test_t6_tokens::test_folding_damage[True-links]
mind_server.tests.test_t6_tokens::test_l3_off_and_io_failure
mind_server.tests.test_t6_tokens::test_token_write_failure
```

## Brief 69: T8 fail-once proof (2026-12-08)

All 45 new test instances failed before being trusted. 29 deliberate production regression groups cover the initial 42 instances (44 failed executions). Three later edge regressions failed on their original production behavior before being fixed. Relevant canary and required-ledger mutation groups were repeated after those fixes (6 further failed executions). Total: 53 failed executions, 45 unique new instances, no setup errors. Original production bytes were restored after each mutation. No subprocess inherits stdin.

Evidence is under SCRATCH (scratch-brief69): mutate69.py, mutate69.log, mutate69-recheck.log, mutations69.json, mutation-*.log/.xml, red-edges.log/.xml, red-keep.log/.xml. The scratch inventory check matches the complete collected T8 test set to the failing XML cases.

Groups:

```text
os-lock: 2 failed
schema-four: 1 failed
parse-mode: 1 failed
pin-hash: 1 failed
first-file: 1 failed
foundation-findings: 7 failed
operator-lock: 2 failed
seal-drain: 1 failed
keep-refusal: 1 failed
none-checked: 1 failed
checkpoint-lock: 1 failed
keep-link-audit: 1 failed
internal-layer: 1 failed
prefix: 1 failed
growth: 1 failed
chain: 1 failed
canaries: 1 failed
missing-ledger: 2 failed
short-ledger: 1 failed
dangling-recovery: 2 failed
manifest-resource: 1 failed
unsealed-recovery: 1 failed
accept-disabled: 1 failed
accept-bytes: 1 failed
cached-check: 1 failed
finding-order: 1 failed
required-ledgers: 5 failed
manifest-shape: 2 failed
accepted-baseline: 1 failed
red-edges: 2 failed
red-keep: 1 failed
recheck canaries: 1 failed
recheck required-ledgers: 5 failed
```

Every new instance:

```text
mind_server/tests/test_t8_edges.py::test_acceptance_binds_canary_registry_bytes
mind_server/tests/test_t8_edges.py::test_keep_refusal_after_record_is_audited
mind_server/tests/test_t8_edges.py::test_missing_observation_anchor_with_records_fails_closed
mind_server/tests/test_t8_foundation.py::test_first_pin_and_resource
mind_server/tests/test_t8_foundation.py::test_foundation_findings[changed]
mind_server/tests/test_t8_foundation.py::test_foundation_findings[missing]
mind_server/tests/test_t8_foundation.py::test_foundation_findings[path]
mind_server/tests/test_t8_foundation.py::test_foundation_findings[pin_bad]
mind_server/tests/test_t8_foundation.py::test_foundation_findings[pin_missing]
mind_server/tests/test_t8_foundation.py::test_foundation_findings[unreadable]
mind_server/tests/test_t8_foundation.py::test_foundation_findings[utf8]
mind_server/tests/test_t8_foundation.py::test_missing_first_foundation
mind_server/tests/test_t8_foundation.py::test_pin_operator_lock
mind_server/tests/test_t8_seal.py::test_integrity_not_layer_gated
mind_server/tests/test_t8_seal.py::test_keep_episode_links_in_audit
mind_server/tests/test_t8_seal.py::test_none_second_seal_and_chain
mind_server/tests/test_t8_seal.py::test_partial_keep_refusal
mind_server/tests/test_t8_seal.py::test_seal_order_offsets_and_audit
mind_server/tests/test_t8_seal.py::test_waiting_write_belongs_to_next_checkpoint
mind_server/tests/test_t8_wake.py::test_accept_command_locks_and_preserves_ledgers
mind_server/tests/test_t8_wake.py::test_accepted_chain_new_baseline
mind_server/tests/test_t8_wake.py::test_exact_operator_acceptance[False]
mind_server/tests/test_t8_wake.py::test_exact_operator_acceptance[True]
mind_server/tests/test_t8_wake.py::test_findings_order_and_cached_check
mind_server/tests/test_t8_wake.py::test_invalid_manifest_shape_preserved[shape0]
mind_server/tests/test_t8_wake.py::test_invalid_manifest_shape_preserved[shape1]
mind_server/tests/test_t8_wake.py::test_missing_nonrequired_ledger_is_not_recreated
mind_server/tests/test_t8_wake.py::test_recover_between_manifest_and_seal[False]
mind_server/tests/test_t8_wake.py::test_recover_between_manifest_and_seal[True]
mind_server/tests/test_t8_wake.py::test_required_write_ledger_fail_closed[audit]
mind_server/tests/test_t8_wake.py::test_required_write_ledger_fail_closed[canary_changed]
mind_server/tests/test_t8_wake.py::test_required_write_ledger_fail_closed[canary_missing]
mind_server/tests/test_t8_wake.py::test_required_write_ledger_fail_closed[manifests]
mind_server/tests/test_t8_wake.py::test_required_write_ledger_fail_closed[observations]
mind_server/tests/test_t8_wake.py::test_unsealed_wake_recovery_and_manifest_resource
mind_server/tests/test_t8_wake.py::test_wake_byte_checks[append]
mind_server/tests/test_t8_wake.py::test_wake_byte_checks[canaries]
mind_server/tests/test_t8_wake.py::test_wake_byte_checks[chain]
mind_server/tests/test_t8_wake.py::test_wake_byte_checks[missing]
mind_server/tests/test_t8_wake.py::test_wake_byte_checks[prefix]
mind_server/tests/test_t8_wake.py::test_wake_byte_checks[short]
mind_server/tests/test_t8_writer.py::test_dead_process_releases_lock
mind_server/tests/test_t8_writer.py::test_parse_failure_preserves_evidence
mind_server/tests/test_t8_writer.py::test_shared_ledger_lock
mind_server/tests/test_t8_writer.py::test_version_four_refused
```


## Brief 70: T9a fail-once proof (2026-12-08)

All 76 new instances have observed failures. HTTP12 and events30: six isolated production mutations yield 42 substantive assertion/expected-exception failures and cover all42. Torn helper14: three isolated production mutations yield19 failing executions and cover all14; the startup/resend integration failed before wiring. Sweep14: real sweep plus disabled accounting yields14 assertion failures. Five edge regressions failed on the actual prior behavior before fixes; stale-placeholder retry and variant-refusal-ID assertions were also observed failing before correction. No mutation sources remain in WORK.

Evidence is in SCRATCH: http-events-proof/proof.json and group XML/logs; torn-{no-repair,blocked-repair,unchecked-ranges}.xml and torn-mutations.json; sweep-proof/proof.json and zero-accounting.xml; red3.log; red5.xml; red-stale.log; red-variant-wire.log. fail-once-70.json matches evidence to the complete 76-instance collection. Isolated imports-only red runs and one draft encoding collection error are retained as historical logs, but are not used as the HTTP/events proof. All subprocess runners pass stdin=DEVNULL.

Per-instance evidence:

- `test_t9_edges.py::test_embedded_observation_suffix_is_content` - red5.xml
- `test_t9_edges.py::test_interrupted_backup_copy_can_finish` - red5.xml
- `test_t9_edges.py::test_refused_transition_wire_shape` - red5.xml
- `test_t9_edges.py::test_resolution_split_write_is_recovered` - red5.xml
- `test_t9_edges.py::test_seal_waits_for_http_body` - red5.xml
- `test_t9_events.py::test_canonical_duplicates[blob]` - http-events-proof/event-dedup.xml
- `test_t9_events.py::test_canonical_duplicates[json]` - http-events-proof/event-dedup.xml
- `test_t9_events.py::test_canonical_duplicates[text]` - http-events-proof/event-dedup.xml
- `test_t9_events.py::test_transition_matrix[delivered-delivered]` - http-events-proof/status-repeat.xml
- `test_t9_events.py::test_transition_matrix[delivered-failed]` - http-events-proof/status-invalid.xml
- `test_t9_events.py::test_transition_matrix[delivered-generated]` - http-events-proof/status-repeat.xml
- `test_t9_events.py::test_transition_matrix[delivered-missing_result]` - http-events-proof/status-repeat.xml
- `test_t9_events.py::test_transition_matrix[delivered-unconfirmed]` - http-events-proof/status-repeat.xml
- `test_t9_events.py::test_transition_matrix[failed-delivered]` - http-events-proof/status-invalid.xml
- `test_t9_events.py::test_transition_matrix[failed-failed]` - http-events-proof/status-repeat.xml
- `test_t9_events.py::test_transition_matrix[failed-generated]` - http-events-proof/status-invalid.xml
- `test_t9_events.py::test_transition_matrix[failed-missing_result]` - http-events-proof/status-repeat.xml
- `test_t9_events.py::test_transition_matrix[failed-unconfirmed]` - http-events-proof/status-invalid.xml
- `test_t9_events.py::test_transition_matrix[generated-delivered]` - http-events-proof/status-invalid.xml
- `test_t9_events.py::test_transition_matrix[generated-failed]` - http-events-proof/status-invalid.xml
- `test_t9_events.py::test_transition_matrix[generated-generated]` - http-events-proof/status-repeat.xml
- `test_t9_events.py::test_transition_matrix[generated-missing_result]` - http-events-proof/status-invalid.xml
- `test_t9_events.py::test_transition_matrix[generated-unconfirmed]` - http-events-proof/status-repeat.xml
- `test_t9_events.py::test_transition_matrix[missing_result-delivered]` - http-events-proof/status-invalid.xml
- `test_t9_events.py::test_transition_matrix[missing_result-failed]` - http-events-proof/status-invalid.xml
- `test_t9_events.py::test_transition_matrix[missing_result-generated]` - http-events-proof/status-invalid.xml
- `test_t9_events.py::test_transition_matrix[missing_result-missing_result]` - http-events-proof/status-repeat.xml
- `test_t9_events.py::test_transition_matrix[missing_result-unconfirmed]` - http-events-proof/status-invalid.xml
- `test_t9_events.py::test_transition_matrix[unconfirmed-delivered]` - http-events-proof/status-invalid.xml
- `test_t9_events.py::test_transition_matrix[unconfirmed-failed]` - http-events-proof/status-invalid.xml
- `test_t9_events.py::test_transition_matrix[unconfirmed-generated]` - http-events-proof/status-repeat.xml
- `test_t9_events.py::test_transition_matrix[unconfirmed-missing_result]` - http-events-proof/status-invalid.xml
- `test_t9_events.py::test_transition_matrix[unconfirmed-unconfirmed]` - http-events-proof/status-repeat.xml
- `test_t9_events.py::test_two_calls_and_concurrent_one` - http-events-proof/event-dedup.xml
- `test_t9_events.py::test_variant_status_and_resolution` - http-events-proof/event-dedup.xml
- `test_t9_http.py::test_capture_http[channel]` - http-events-proof/model-ingest-tool.xml
- `test_t9_http.py::test_capture_http[integrity]` - http-events-proof/model-ingest-tool.xml
- `test_t9_http.py::test_capture_http[no_key]` - http-events-proof/model-ingest-tool.xml
- `test_t9_http.py::test_capture_http[schema]` - http-events-proof/model-ingest-tool.xml
- `test_t9_http.py::test_capture_http[self]` - http-events-proof/model-ingest-tool.xml
- `test_t9_http.py::test_capture_http[source]` - http-events-proof/model-ingest-tool.xml
- `test_t9_http.py::test_capture_http[tools]` - http-events-proof/model-ingest-tool.xml
- `test_t9_http.py::test_capture_http[wake]` - http-events-proof/model-ingest-tool.xml
- `test_t9_http.py::test_capture_http[wake_denied]` - http-events-proof/model-ingest-tool.xml
- `test_t9_http.py::test_capture_http[wrong_key]` - http-events-proof/model-ingest-tool.xml
- `test_t9_http.py::test_memory_tool_config[False]` - http-events-proof/memory-own-field.xml
- `test_t9_http.py::test_memory_tool_config[True]` - http-events-proof/memory-own-validator.xml
- `test_t9_sweep.py::test_fixture_drain[cutoff]` - sweep-proof/zero-accounting.xml
- `test_t9_sweep.py::test_fixture_drain[ignored]` - sweep-proof/zero-accounting.xml
- `test_t9_sweep.py::test_fixture_drain[missing]` - sweep-proof/zero-accounting.xml
- `test_t9_sweep.py::test_fixture_drain[once]` - sweep-proof/zero-accounting.xml
- `test_t9_sweep.py::test_fixture_drain[partial]` - sweep-proof/zero-accounting.xml
- `test_t9_sweep.py::test_fixture_drain[resolution]` - sweep-proof/zero-accounting.xml
- `test_t9_sweep.py::test_fixture_drain[restart]` - sweep-proof/zero-accounting.xml
- `test_t9_sweep.py::test_fixture_drain[unconfirmed]` - sweep-proof/zero-accounting.xml
- `test_t9_sweep.py::test_recovered_registered_wake` - sweep-proof/zero-accounting.xml
- `test_t9_sweep.py::test_sweep_edges[durability]` - sweep-proof/zero-accounting.xml
- `test_t9_sweep.py::test_sweep_edges[error_memory]` - sweep-proof/zero-accounting.xml
- `test_t9_sweep.py::test_sweep_edges[late_arrival]` - sweep-proof/zero-accounting.xml
- `test_t9_sweep.py::test_sweep_edges[late_confirmation]` - sweep-proof/zero-accounting.xml
- `test_t9_sweep.py::test_sweep_edges[partial_complete]` - sweep-proof/zero-accounting.xml
- `test_t9_torn.py::test_blocking_check_prevents_repair[finding]` - torn-blocked-repair.xml
- `test_t9_torn.py::test_blocking_check_prevents_repair[required]` - torn-blocked-repair.xml
- `test_t9_torn.py::test_crash_at_phase_repaired_next_start[a]` - torn-no-repair.xml, torn-unchecked-ranges.xml
- `test_t9_torn.py::test_crash_at_phase_repaired_next_start[b]` - torn-no-repair.xml, torn-unchecked-ranges.xml
- `test_t9_torn.py::test_crash_at_phase_repaired_next_start[c]` - torn-no-repair.xml, torn-unchecked-ranges.xml
- `test_t9_torn.py::test_crash_during_torn_append_extends_whole_run` - torn-no-repair.xml, torn-unchecked-ranges.xml
- `test_t9_torn.py::test_nonrepairable_damage_never_writes[hash]` - torn-no-repair.xml
- `test_t9_torn.py::test_nonrepairable_damage_never_writes[manifests]` - torn-no-repair.xml
- `test_t9_torn.py::test_nonrepairable_damage_never_writes[middle]` - torn-no-repair.xml
- `test_t9_torn.py::test_nonrepairable_damage_never_writes[null]` - torn-no-repair.xml
- `test_t9_torn.py::test_nonrepairable_damage_never_writes[offset]` - torn-no-repair.xml
- `test_t9_torn.py::test_nonrepairable_damage_never_writes[shape]` - torn-no-repair.xml
- `test_t9_torn.py::test_range_cannot_hide_valid_or_partial_line` - torn-unchecked-ranges.xml
- `test_t9_torn.py::test_startup_repairs_and_resent_event_lands_once` - red3.log (startup assertion failed before repair wiring)
- `test_t9_torn.py::test_tail_ranges_preserve_bytes_and_repeat` - torn-no-repair.xml, torn-unchecked-ranges.xml


## Brief 71: T11 fail-once proof (2026-12-08)

All 79 new instances have observed failures on copied, deliberately broken
production sources under SCRATCH; WORK was never mutated for these proofs.
Original pre-feature runs also failed all 59 link and all 20 associate instances.

Isolated mutations: reject every link, omit automatic from links, accept schema6
(proof-links: 58 failed, 1 passed); return empty association results without
validation and permit typed inspect edges (proof-associate: 20 failed); bypass
reason shape and nonempty validation (proof-reason: the remaining 1 failed).
The union is exactly the 79-instance inventory in fail-once-71.json.
All failures are call/assertion failures, not collection/setup errors.
Logs, XML and mutation runners remain in SCRATCH.

Per-instance evidence:

- `test_t11_associate.py::test_associate_refuses[args0-bad_depth]` - proof-associate.xml
- `test_t11_associate.py::test_associate_refuses[args1-bad_depth]` - proof-associate.xml
- `test_t11_associate.py::test_associate_refuses[args2-bad_type]` - proof-associate.xml
- `test_t11_associate.py::test_associate_refuses[args3-unknown_record]` - proof-associate.xml
- `test_t11_associate.py::test_best_paths` - proof-associate.xml
- `test_t11_associate.py::test_cap_recency_bytes_purity` - proof-associate.xml
- `test_t11_associate.py::test_evidence_unchanged` - proof-associate.xml
- `test_t11_associate.py::test_previews[belief-statement]` - proof-associate.xml
- `test_t11_associate.py::test_previews[commitment-what]` - proof-associate.xml
- `test_t11_associate.py::test_previews[episode-text]` - proof-associate.xml
- `test_t11_associate.py::test_previews[impression-statement]` - proof-associate.xml
- `test_t11_associate.py::test_previews[observation-bytes_ref]` - proof-associate.xml
- `test_t11_associate.py::test_previews[observation-missing]` - proof-associate.xml
- `test_t11_associate.py::test_previews[observation-raw]` - proof-associate.xml
- `test_t11_associate.py::test_previews[percept-reading]` - proof-associate.xml
- `test_t11_associate.py::test_previews[procedure-statement]` - proof-associate.xml
- `test_t11_associate.py::test_previews[ruling-decision]` - proof-associate.xml
- `test_t11_associate.py::test_previews[thread-question]` - proof-associate.xml
- `test_t11_associate.py::test_superseded_and_hidden` - proof-associate.xml
- `test_t11_associate.py::test_walk` - proof-associate.xml
- `test_t11_links.py::test_automatic_from[False]` - proof-links.xml
- `test_t11_links.py::test_automatic_from[True]` - proof-links.xml
- `test_t11_links.py::test_duplicate_and_layer` - proof-links.xml
- `test_t11_links.py::test_kind_rules[about-belief-commitment-True]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[about-belief-observation-True]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[about-belief-ruling-True]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[about-belief-thread-True]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[about-commitment-commitment-True]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[about-commitment-observation-True]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[about-commitment-ruling-True]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[about-commitment-thread-True]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[about-thread-commitment-True]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[about-thread-observation-True]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[about-thread-ruling-True]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[about-thread-thread-True]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[cites-belief-commitment-True]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[cites-belief-observation-True]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[cites-belief-ruling-True]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[cites-belief-thread-True]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[cites-commitment-commitment-True]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[cites-commitment-observation-True]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[cites-commitment-ruling-True]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[cites-commitment-thread-True]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[cites-thread-commitment-True]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[cites-thread-observation-True]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[cites-thread-ruling-True]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[cites-thread-thread-True]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[from-belief-commitment-False]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[from-belief-observation-False]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[from-belief-ruling-False]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[from-belief-thread-False]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[from-commitment-commitment-False]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[from-commitment-observation-False]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[from-commitment-ruling-False]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[from-commitment-thread-True]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[from-thread-commitment-False]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[from-thread-observation-False]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[from-thread-ruling-False]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[from-thread-thread-False]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[serves-belief-commitment-False]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[serves-belief-observation-False]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[serves-belief-ruling-False]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[serves-belief-thread-False]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[serves-commitment-commitment-True]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[serves-commitment-observation-False]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[serves-commitment-ruling-True]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[serves-commitment-thread-True]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[serves-thread-commitment-True]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[serves-thread-observation-False]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[serves-thread-ruling-True]` - proof-links.xml
- `test_t11_links.py::test_kind_rules[serves-thread-thread-True]` - proof-links.xml
- `test_t11_links.py::test_link_refusals[change0-bad_type]` - proof-links.xml
- `test_t11_links.py::test_link_refusals[change1-bad_type]` - proof-links.xml
- `test_t11_links.py::test_link_refusals[change2-schema]` - proof-links.xml
- `test_t11_links.py::test_link_refusals[change3-schema]` - proof-reason.xml
- `test_t11_links.py::test_link_refusals[change4-unknown_record]` - proof-links.xml
- `test_t11_links.py::test_link_refusals[change5-self_link]` - proof-links.xml
- `test_t11_links.py::test_link_refusals[change6-wrong_kind]` - proof-links.xml
- `test_t11_links.py::test_schema_six_refused` - proof-links.xml

## Brief 72: T13 fail-once proof (2026-12-08)

All 20 new test instances failed on deliberately broken production copies under
SCRATCH. Each copy disables its own operator family before lock acquisition and
returns an empty report without doing the operation. WORK was never mutated.
These are call/assertion failures, with no collection or setup errors. Earlier
pre-feature runs also observed 4 operator, 5 backup and 5 restore failures.
The full isolated proofs include the lock refusals and the two later cases.

- `test_t13_operators.py::test_check_clean_tamper_purity` — proof-operators.xml
- `test_t13_operators.py::test_unsealed_and_open` — proof-operators.xml
- `test_t13_operators.py::test_gaps_and_status` — proof-operators.xml
- `test_t13_operators.py::test_locked[check]` — proof-operators.xml
- `test_t13_operators.py::test_locked[gaps]` — proof-operators.xml
- `test_t13_operators.py::test_locked[status]` — proof-operators.xml
- `test_t13_operators.py::test_gaps_figures_and_since` — proof-operators.xml
- `test_t13_backup.py::test_backup_layout_verify` — proof-backup.xml
- `test_t13_backup.py::test_backup_overlap[ledgers]` — proof-backup.xml
- `test_t13_backup.py::test_backup_overlap[install]` — proof-backup.xml
- `test_t13_backup.py::test_backup_overlap[state]` — proof-backup.xml
- `test_t13_backup.py::test_backup_damage_and_interruption` — proof-backup.xml
- `test_t13_backup.py::test_backup_locked[backup]` — proof-backup.xml
- `test_t13_backup.py::test_backup_locked[verify-backup]` — proof-backup.xml
- `test_t13_restore.py::test_restore_equivalent` — proof-restore.xml
- `test_t13_restore.py::test_restore_refusals[nonempty]` — proof-restore.xml
- `test_t13_restore.py::test_restore_refusals[overlap]` — proof-restore.xml
- `test_t13_restore.py::test_restore_refusals[damaged]` — proof-restore.xml
- `test_t13_restore.py::test_restore_refusals[accepted]` — proof-restore.xml
- `test_t13_restore.py::test_restore_locked` — proof-restore.xml

Final-review regression: `test_t13_restore.py::test_restore_refusals[accepted-clean]` failed before recording/enforcing the explicit acceptance flag (red-flag.xml). Total new instances: 21.

## Brief 73 - fix 1
- test_acceptance_not_inherited, test_accepted_start_can_append_then_seal, test_acceptance_covers_auxiliary_bytes: all failed against original code (SCRATCH/fail1.txt), then passed (SCRATCH/pass1.txt, 25 tests).

## Brief 73 - fix 2
- All six test_manifest_anchor_detects_damage and test_manifest_anchor_crash_repair_once cases failed before implementation (fail2.txt); 31 focused tests passed after (pass2.txt).

## Brief 73 - fix 3
- All 12 test_review73_auth cases fail with deliberately broken login implementations: accepting all opens (fail3a.txt, 10 failed), and rejecting failure-mode logins (fail3b.txt, 3 failed). The unmutated handshake suite passes (pass3.txt, 12 passed).

## Brief 73 - fix 4
- test_seal_words_external_through_percept failed before changing seal provenance (fail4.txt), then passed, including the derived belief's external origin. Existing seal expectations now assert external text.

## Brief 73 - fix 5
- test_missing_and_corrupt_blobs_checked_everywhere failed before blob verification (fail5.txt), then passed (pass5).

## Brief 73 - fix 6
- Both test_live_integrity_soft_gate and test_preseal_reverifies_without_whoami failed before the unified gate (fail6.txt); passed after. Existing tests now enforce global degradation, hard-mode refusal and audit-only soft reads.

## Brief 73 - fix 7
- test_partial_final_blob_retry_is_atomic failed on a partial final blob (fail7.txt); passed after exclusive publication and quarantine (pass7).

## Brief 73 - fix 8
- Both test_writer_failure_latches_and_restart_syncs cases failed without a latch (fail8.txt), then passed with observation/audit fsync injection (pass8c).

## Brief 73 - fix 9
- Both test_schema_error_never_echoes_large_value and test_large_success_keeps_prefix_and_count failed before bounded answers (fail9.txt); passed after (pass9).

## Brief 73 - fix 10
- test_equal_length_transcript_replacement_resweeps_replays failed without cursor hashes (fail10.txt); passed after prefix checking and replay accounting (pass10).

Supplementary startup regression: exact accepted prefix damage plus a permitted first-anchor crash failed before the startup acceptance-view correction (SCRATCH/combined-before.txt), then passed (SCRATCH/combined-after.txt). This probe is SCRATCH-only and adds no pytest instance.

Final integration: test_live_integrity_soft_gate additionally verifies decreasing wake allowance without persistent budget writes. This assertion failed before memory-only soft budgeting (SCRATCH/soft-budget-before.txt) and passed afterward (SCRATCH/soft-budget-after.txt).

## Brief 74 - fix 1
- test_empty_manifest_after_seal[True/False] and test_never_sealed_and_orphan_anchor failed before the zero-manifest anchor check (SCRATCH74/fail1.txt), then passed (pass1). Regression coverage only: a header-only, never-sealed store with no anchor gives no finding (passes on the baseline too).

## Brief 74 - fix 2
- All eight test_replacement_restart cases (short/long replacement x crash after gap, after reset, after an intermediate advance, none) and test_repeated_replacements (A->B->A->B, three gaps) failed before durable gap ordering and cursor generations (fail2.txt), then passed (pass2).

## Brief 74 - fix 3
- test_real_stream_and_idle_transport_end[eviction/expiry] and test_revoked_dispatch_and_shared_capture failed before revocation (fail3.txt), then passed (pass3). test_dispatch_revocation_boundary[inside=False/True] checks the second liveness check and that a write already inside its section finishes with its audit entry.
- Mutation: with asyncio.shield removed from _call_tool's capture wait, test_revoked_dispatch_and_shared_capture and test_other_caller_and_ingest_survive fail (SCRATCH74/mutation-shield.txt). test_other_caller_and_ingest_survive's ingest body lacked route='hook' when Codex stopped (400); POE added it.

## Brief 74 - fix 4
- test_challenge_flood, test_challenge_authentication[0/16/24/foreign/expired/old] and test_used_success_only_and_audit_atomicity failed on the baseline (fail4.txt), then passed (pass4). The baseline fails them only because it refuses 56-byte challenges, so this is not evidence for the MAC check.
- Mutation: with the MAC comparison in Sessions.open skipped, test_challenge_authentication[0], [16], [24] and [foreign] fail (SCRATCH74/mutation-mac.txt); each tampered or foreign challenge is signed correctly by the test agent key, so the MAC is the only thing wrong.
- Removed: brief 73's "17th challenge is 429" assertion in test_session_limits_restart_registration_and_audit (there is no challenge pool now). test_login_signature_refusals[expired] now expires by the challenge's own deadline.
- Regression coverage only (pass on the baseline too): a bad signature leaves the challenge usable; two concurrent opens with one challenge give one session (brief 73's test).

## Brief 74 follow-up - mcp internals guard (POE, 10 Dec)
- test_missing_internals_refuse_to_serve[_server_instances/_discard_session] fails before the guard (no check_session_manager; nothing refuses), then passes. test_installed_mcp_has_revocation_internals is regression coverage: it passes on mcp 1.30.0 and fails the day an upgrade drops either internal.

## Brief 75 — T9b, T12 and T14

Fail-once checks ran against disposable source mirrors, never the development
working tree or a live installation. Each named mutation produced pytest exit 1;
the source was restored afterwards. Logs and the machine-readable results are in
SCRATCH75 (`fail-once-results.json`, `fail-once-<name>.txt`).

- `reader-step`: match GENERIC N to planner N-2 instead of N-1; the real-probe
  transcript/host-call-id test fails.
- `probe-isolation`: disable the expected server-id comparison; a probe-targeted
  ingest reaches the wrong installation and the refusal test fails.
- The agent-side checks cover the lease, durable IDs, hook registration,
  installer secrecy, readiness evidence chain, protocol tool registry,
  rollback and freeze hashes (see its tests/MIND-FAIL-ONCE.md).

The first hook-registration mutation escaped detection: the test checked its
wake number but not its endpoint. The assertion was strengthened to require
`/wake`; the repeated mutation then failed. This is recorded as an actual
validator correction, not presented as an initial pass.

Regression found by the broad package suite: a stale placeholder after resolution
must keep returning the original placeholder ID. The new boundary-before-hook
handling initially returned the resolved result ID instead. The condition now
preserves the established placeholder path; the 35 event/capture/probe checks pass.

Real fixture copies retain step types, tool arguments, timing shape and output.txt
bytes. Public JSON fixtures replace the local user-path prefix with a synthetic
fixture root to satisfy repository privacy checks. fixture-origin.json records
both hashes; the untouched source copies remain in SCRATCH75.

Additional Brief 75 mutations (same disposable-mirror protocol):
- `probe-copy-live-path`: deliberately configure the probe copy to use the source
  ledger directory. The sealed-source test fails its final byte-for-byte ledger
  comparison, proving that an actual probe write leaking to that source is caught.
- `shim-retry`: remove the second authenticated request attempt. The client tests
  fail for direct and ExceptionGroup-wrapped 401s, including repeated refusal.
- `loopback-only`: disable the capture-origin check. The no-network tests fail
  before a dummy key can be sent to an external or non-origin URL.
- `freeze-hash` was strengthened: the mutation now writes a well-formed but wrong
  SHA-256 value, and the test compares it against the actual protocol bytes.

A probe copy starts a new session/wake after the copied records, so a sealed
source does not leave the probe shim permanently outside an open wake. The
fixture verifies a copy of a sealed source, writes and captures in the copy,
and checks that every source-ledger byte remains unchanged.

## Astra's re-check of brief 76 - ignored tools (POE, 10 Dec)
- test_unhooked_ignored_step_does_not_block_later_result failed before the fix (the reader waited for a hook on a configured ignore_tools step and never reached the later result; SCRATCH76/poe/ignored-fail.txt), then passed on 3.14 and 3.12.
