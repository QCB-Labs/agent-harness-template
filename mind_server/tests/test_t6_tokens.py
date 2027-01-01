import json
import pytest
from mind_server.server import MindServer
from mind_server.state import ledger_rows


def server(config):
    config.layers.L2 = config.layers.L3 = True
    config.limits.wake_bytes = 1000000
    return MindServer(config)


def test_deleted_record_count(config):
    s = server(config)
    s.observe(raw='known')
    assert s.recall('known')['space']['scanned'] == 1
    path = s.store.root / 'observations.jsonl'
    lines = path.read_bytes().splitlines(keepends=True)
    path.write_bytes(b''.join(lines[:2]))
    a = s.recall('known')
    assert a['space']['scanned'] == 0 and a['null_token']


@pytest.mark.parametrize('damage', ['line', 'remove_canary', 'change_canary', 'missing'])
def test_damaged_scan(config, damage):
    s = server(config)
    path = s.store.root / 'observations.jsonl'
    data = path.read_bytes()
    if damage == 'line':
        path.write_bytes(data + b'{broken\n')
    elif damage == 'remove_canary':
        path.write_bytes(data.splitlines(keepends=True)[0])
    elif damage == 'change_canary':
        path.write_bytes(data.replace(b'"value":', b'"changed":'))
    else:
        path.unlink()
    a = s.recall('nothing')
    assert a['degraded'] and 'observations' in a['failed'] and 'null_token' not in a
    assert 'null_token' not in s.recall('nothing', ledgers=['beliefs'])
    from mind_server.store import Refused
    with pytest.raises(Refused, match='Repair'):
        s.store.append('threads', dict(kind='thread'), 'thr_')
    if damage == 'line':
        path.write_bytes(b'[]\n'+data.splitlines(keepends=True)[1])
        a = s.recall('nothing')
        assert a['degraded'] and 'observations' in a['failed'] and 'null_token' not in a


@pytest.mark.parametrize('ledger', ['links', 'events'])
@pytest.mark.parametrize('missing', [False, True])
def test_folding_damage(config, ledger, missing):
    s = server(config)
    path = s.store.root / (ledger + '.jsonl')
    if missing:
        path.unlink()
    else:
        with path.open('ab') as stream:
            stream.write(b'{broken\n')
    a = s.recall('nothing', ledgers=['beliefs'])
    assert a['degraded'] and a['failed'] == [ledger] and 'null_token' not in a


@pytest.mark.asyncio
async def test_exact_token_and_durability(config):
    s = server(config)
    a = await s.call_tool('recall', dict(query='nothing', ledgers=['observations'], kinds=['observation'],
                 since='2026-01-01T00:00:00Z', include_superseded=True))
    rows = list(ledger_rows(s.store.root / 'tokens.jsonl'))
    assert len(rows) == 1 and rows[0]['token'] == a['null_token']
    audit = json.loads(s.audit_path.read_bytes().splitlines()[-1])
    assert audit['landed'] == [rows[0]['id']] and audit['output'] == a
    import hashlib
    r = rows[0]
    body = dict(query=r['query'], space=r['space'], clock=r['at'], wake=r['wake'])
    assert r['token'] == 'NULL:' + hashlib.sha256(json.dumps(body, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()[:16]
    assert r['space'] == {k: a['space'][k] for k in ('ledgers', 'kinds', 'since', 'include_superseded')}
    s.observe(raw='known')
    assert 'null_token' not in s.recall('known')
    s.config.layers.L3 = False
    assert 'null_token' not in s.recall('nothing')


def test_token_write_failure(config, monkeypatch):
    s = server(config)
    real = s.store.append
    def append(ledger, *args, **kwargs):
        if ledger == 'tokens':
            raise OSError('disk')
        return real(ledger, *args, **kwargs)
    monkeypatch.setattr(s.store, 'append', append)
    a = s.recall('nothing')
    assert a['degraded'] and a['failed'] == ['tokens'] and 'null_token' not in a


def test_l3_off_and_io_failure(config, monkeypatch):
    s = server(config)
    from pathlib import Path
    real = Path.read_bytes
    def read(path):
        if path.name == 'beliefs.jsonl':
            raise PermissionError('unreadable')
        return real(path)
    monkeypatch.setattr(Path, 'read_bytes', read)
    a = s.recall('nothing')
    assert a['degraded'] and a['failed'] == ['beliefs'] and 'null_token' not in a
    config.layers.L3 = False
    a = s.recall('nothing')
    assert a['degraded'] and 'null_token' not in a
