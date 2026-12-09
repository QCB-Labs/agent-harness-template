import hashlib
import json
import pytest
from test_t6_tokens import server
from mind_server.wake_budget import read_budget
from mind_server.budgets import serialize


def blob(s, text):
    s.config.limits.max_inline_bytes = 1
    return s.observe(raw=text)['id']


def test_blob_ranges(config):
    s = server(config)
    identifier = blob(s, '\u00e9\U0001f600abc\u00e9')
    a = s.read_blob(identifier, length=3)
    assert (a['offset'], a['length'], a['text'], a['more']) == (0, 2, '\u00e9', True)
    a = s.read_blob(identifier, offset=2, length=1)
    assert (a['offset'], a['length'], a['text'], a['more']) == (2, 4, '\U0001f600', True)
    a = s.read_blob(identifier, offset=3, length=4)
    assert (a['offset'], a['length'], a['text']) == (6, 1, 'a')
    a = s.read_blob(identifier, offset=9)
    assert (a['offset'], a['length'], a['text'], a['more']) == (9, 2, '\u00e9', False)
    assert a['size'] == 11 and a['sha256'] == hashlib.sha256('\u00e9\U0001f600abc\u00e9'.encode()).hexdigest()


@pytest.mark.asyncio
@pytest.mark.parametrize('args', [dict(offset=-1), dict(length=-1), dict(length=0),
                                  dict(offset=2), dict(offset=3), dict(offset=1, length=1)])
async def test_blob_bad_range(config, args):
    s = server(config)
    identifier = blob(s, '\u00e9')
    a = await s.call_tool('read_blob', dict(observation_id=identifier, **args))
    assert a['failed_check'] == 'bad_range'


@pytest.mark.asyncio
@pytest.mark.parametrize('damage', ['missing', 'unreadable', 'changed', 'invalid_utf8'])
async def test_blob_damage(config, monkeypatch, damage):
    s = server(config)
    identifier = blob(s, '\u00e9')
    from mind_server.state import read_state
    assert s.read_blob(identifier)['text'] == '\u00e9'
    ref = read_state(s.store)[0][identifier]['content']['bytes_ref']
    path = s.store.resolve_blob(ref['path'])
    if damage == 'missing':
        path.unlink()
    elif damage == 'unreadable':
        from pathlib import Path
        real = Path.read_bytes
        def read(p):
            if p == path:
                raise PermissionError('blob denied')
            return real(p)
        monkeypatch.setattr(Path, 'read_bytes', read)
    elif damage == 'changed':
        path.write_bytes(b'changed')
    else:
        path.write_bytes(b'\xff')
        ledger = s.store.root / 'observations.jsonl'
        ledger.write_bytes(ledger.read_bytes().replace(ref['sha256'].encode(), hashlib.sha256(b'\xff').hexdigest().encode()))
        path.rename(path.with_name(hashlib.sha256(b'\xff').hexdigest()))
    a = await s.call_tool('read_blob', dict(observation_id=identifier))
    assert a['failed_check'] == ('blob_missing' if damage in ('missing', 'unreadable') else 'blob_damaged')
    answer = s.recall(a['failed_check'], ledgers=['refusals'])
    assert answer['space']['matched'] == (1 if damage == 'invalid_utf8' else 0)
    if damage != 'invalid_utf8':
        assert answer['degraded']


@pytest.mark.asyncio
async def test_blob_kind_and_layer(config):
    s = server(config)
    identifier = s.observe(raw='inline')['id']
    assert (await s.call_tool('read_blob', dict(observation_id=identifier)))['failed_check'] == 'not_a_blob'
    assert (await s.call_tool('read_blob', dict(observation_id='unknown')))['failed_check'] == 'unknown_record'
    identifier = blob(s, '\u00e9')
    config.layers.L1 = False
    assert (await s.call_tool('read_blob', dict(observation_id=identifier)))['failed_check'] == 'layer_disabled'


@pytest.mark.asyncio
async def test_blob_cap_and_shared_accounting(config):
    s = server(config)
    identifier = blob(s, ('\u00e9"\\\n\U0001f600')*8000)
    before = read_budget(s.store)
    result = await s._transport_call('read_blob', dict(observation_id=identifier))
    a = result.structuredContent
    assert a['more'] and a['length'] > 0
    assert a['bytes'] == len(result.content[0].text.encode()) <= config.limits.answer_bytes
    assert read_budget(s.store)['bytes_spent'] == before['bytes_spent'] + a['bytes']
    assert read_budget(s.store)['records_returned'] == before['records_returned']
    b = s.recall('not found')
    assert read_budget(s.store)['bytes_spent'] == a['bytes'] + b['bytes']
    assert a['text'].encode() == ('\u00e9"\\\n\U0001f600'*8000).encode()[a['offset']:a['offset']+a['length']]
    from mind_server.wake_budget import write_budget
    write_budget(s.store, dict(wake=config.session.wake, bytes_spent=config.limits.wake_bytes-1000, records_returned=0))
    a = s.read_blob(identifier)
    assert a['more'] and 0 < a['bytes'] <= 1000
    assert a['wake_bytes_left'] == 1000-a['bytes']


def test_canaries_hidden_in_all_readers(config):
    s = server(config)
    from mind_server.canaries import registry
    anchors = []
    for name in registry(s.store):
        anchors.append(json.loads((s.store.root / (name + '.jsonl')).read_bytes().splitlines()[1])['value'])
    identifier = blob(s, '\u00e9abc')
    answers = [s.recall(''), s.inspect(identifier), s.recent_observations(),
               s.open_threads(), s.open_commitments(), s.read_blob(identifier)]
    for a in answers:
        assert all(value not in serialize(a) for value in anchors)
    assert answers[0]['space']['scanned'] == answers[0]['space']['matched'] == 1
    assert 'canary' not in {r['kind'] for r in answers[0]['records']}
    # The anchor is present even when checking is off; toggling L3 enables it.
    config.layers.L3 = False
    path = s.store.root / 'observations.jsonl'
    lines = path.read_bytes().splitlines(keepends=True)
    path.write_bytes(lines[0]+b''.join(lines[2:]))
    a = s.recall('')
    assert 'degraded' not in a and 'null_token' not in a and a['space']['scanned'] == 1
    config.layers.L3 = True
    assert s.recall('')['degraded']
