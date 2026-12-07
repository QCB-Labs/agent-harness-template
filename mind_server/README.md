# Mind server

Independent Python 3.12+ package for T1–T3: loopback MCP identity and durable
observations. There is no harness adapter, retrieval, capture, or seal service yet.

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
Observations, refusals and audit entries use append-only JSONL with schema 1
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
