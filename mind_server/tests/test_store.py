import hashlib
import json
import random
from pathlib import Path

import pytest
from mind_server import store as module
from mind_server.store import Store, Refused, record_id


def test_claimed_fields_and_id(config):
    store = Store(config)
    trusted = {'kind': 'observation', 'at': 'server', 'author': config.session.model_dump(),
               'authority': {'instruction': False}, 'external_origin': True, 'lifecycle': 'active', 'used_in': []}
    caller = {'id': 'fake', 'at': 'yesterday', 'authority': True, 'author': 'fake',
              'external_origin': False, 'used_in': ['fake'], 'lifecycle': 'gone', 'content': 'ÃƒÆ’Ã‚Â©'}
    result = store.record(caller, fields=trusted)
    for key in caller.keys() & module.SERVER_FIELDS:
        assert result['claimed_' + key] == caller[key]
        if key != 'id':
            assert result[key] == trusted[key]
    body = {k: v for k, v in result.items() if k != 'id'}
    expected = hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()[:16]
    assert result['id'] == 'obs_' + expected


def test_reserved_field(config):
    with pytest.raises(Refused, match='reserved') as error:
        Store(config).record({'claimed_x': 1}, fields={})
    assert error.value.check == 'reserved_field'


def test_collision_no_change(config, monkeypatch):
    store = Store(config)
    monkeypatch.setattr(module, 'record_id', lambda *args: 'obs_' + 'a' * 16)
    store.record({'raw': 'first'}, fields={})
    path = store.root / 'observations.jsonl'
    before = path.read_bytes()
    with pytest.raises(Refused) as error:
        store.record({'raw': 'second'}, fields={})
    assert error.value.check == 'id_collision'
    assert path.read_bytes() == before


def test_unknown_header(config):
    store = Store(config)
    path = store.root / 'observations.jsonl'
    path.write_text('{"kind":"ledger_header","schema_version":99,"ledger":"observations"}\n')
    store.close()
    with pytest.raises(ValueError, match='schema_version'):
        Store(config)


def test_append_only_random(config):
    store = Store(config)
    rng = random.Random(64)
    previous = b''
    for number in range(80):
        store.record({'content': [number, rng.randrange(10000)]}, fields={})
        current = (store.root / 'observations.jsonl').read_bytes()
        assert current.startswith(previous)
        assert current.splitlines(keepends=True)[:len(previous.splitlines())] == previous.splitlines(keepends=True)
        previous = current
    header = json.loads(previous.splitlines()[0])
    assert set(header) == {'kind', 'schema_version', 'ledger', 'created_at'}


def test_durable_before_return(config, monkeypatch):
    from mind_server import server_io
    store = Store(config)
    store.ledger('observations')
    real = server_io.os.fsync
    calls = []
    def fsync(fd):
        calls.append(fd)
        real(fd)
    monkeypatch.setattr(server_io.os, 'fsync', fsync)
    result = store.record({'raw': 'durable'}, fields={})
    assert calls and result['id']
    def failed(fd):
        raise OSError('fsync failed')
    monkeypatch.setattr(server_io.os, 'fsync', failed)
    with pytest.raises(OSError, match='fsync failed'):
        store.record({'raw': 'no success'}, fields={})


@pytest.mark.asyncio
async def test_one_audit_per_call_and_private(config):
    from mind_server.server import MindServer
    server = MindServer(config)
    baseline = len(server.audit_path.read_text().splitlines())
    answers = []
    for name, args in [('whoami', {}), ('whoami', {'wake': 999}), ('audit', {})]:
        answers.append(await server.call_tool(name, args))
    entries = [json.loads(line) for line in server.audit_path.read_text().splitlines()[baseline:]]
    assert len(entries) == 3
    for entry, answer in zip(entries, answers):
        assert entry['output'] == answer
        assert entry['input'] in [{}, {'wake': 999}]
    assert entries[1]['refused'] and entries[2]['refused']
    assert all('startup' not in json.dumps(answer) for answer in answers)
    assert {tool.name for tool in await server.list_tools()} == {'seal', 'whoami', 'observe', 'propose', 'inspect', 'recent_observations', 'resolve', 'thread_close', 'commitment_close', 'recall', 'read_blob', 'link', 'associate'}
    assert {str(r.uri) for r in await server.list_resources()} == {'mind://manifest', 'mind://foundation', 'mind://threads/open', 'mind://commitments/open'}
