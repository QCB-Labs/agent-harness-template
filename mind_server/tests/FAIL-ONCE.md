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
