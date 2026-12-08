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
