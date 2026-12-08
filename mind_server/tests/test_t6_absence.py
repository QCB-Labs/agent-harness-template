from copy import deepcopy
import pytest
from test_t4 import proposal
from test_t6_tokens import server


def claim(s, **kwargs):
    a = s.recall('absent', ledgers=['observations', 'beliefs'], kinds=['belief'],
                 since='2026-01-01T00:00:00Z')
    r = proposal('belief', [])['record']
    r.update(claim_type='absence', null_token=a['null_token'])
    r['content']['space'] = {k: a['space'][k] for k in ('ledgers', 'kinds', 'since', 'include_superseded')}
    return r


@pytest.mark.asyncio
@pytest.mark.parametrize('case', ['missing', 'unknown', 'wake', 'server'])
async def test_invalid_token(config, case):
    s = server(config)
    r = claim(s)
    if case == 'missing':
        del r['null_token']
    elif case == 'unknown':
        r['null_token'] = 'NULL:unknown'
    elif case == 'wake':
        config.session.wake += 1
    else:
        from mind_server.server import MindServer
        s.store.close()
        s = MindServer(config)
    a = await s.call_tool('propose', dict(kind='belief', record=r))
    assert a['failed_check'] == 'absence_without_token'


@pytest.mark.asyncio
@pytest.mark.parametrize('changes', [
    dict(ledgers=['threads']), dict(ledgers=[]), dict(ledgers=['cards']),
    dict(kinds=None), dict(kinds=['observation']), dict(since=None),
    dict(since='2025-01-01T00:00:00Z'), dict(include_superseded=True),
    dict(ledgers='observations'), dict(since='invalid'), dict(kinds='belief'), None, dict(extra=True)])
async def test_widened_space(config, changes):
    s = server(config)
    r = claim(s)
    if changes is None:
        del r['content']['space']
    else:
        r['content']['space'].update(changes)
    a = await s.call_tool('propose', dict(kind='belief', record=r))
    assert a['failed_check'] == 'space_mismatch'


@pytest.mark.asyncio
async def test_absence_root_and_narrowing(config):
    s = server(config)
    r = claim(s)
    original = deepcopy(r['content']['space'])
    r['content']['space'].update(ledgers=['beliefs'], kinds=[], since='2026-02-01T00:00:00Z')
    r['content']['searched'] = {'query': 'forged'}
    del r['derived_from']
    before = deepcopy(r)
    a = await s.call_tool('propose', dict(kind='belief', record=r))
    assert 'id' in a and r == before
    inspected = s.inspect(a['id'])
    root = inspected['back'][0]['record']
    assert root['kind'] == 'token' and root['token'] == r['null_token']
    stored = inspected['record']
    assert stored['derived_from'] == [root['id']]
    assert stored['content']['searched'] == dict(query='absent', space=original)
    assert stored['content']['claimed_searched'] == {'query': 'forged'}
    assert s.inspect(root['id'])['forward'][0]['record']['id'] == a['id']
    b = await s.call_tool('propose', proposal('belief', [a['id']]))
    assert 'id' in b and any(x['record']['kind'] == 'token' for x in s.inspect(b['id'], depth=2)['back'])
    config.layers.L3 = False
    assert (await s.call_tool('propose', dict(kind='belief', record=r)))['failed_check'] == 'layer_disabled'


@pytest.mark.asyncio
async def test_absence_other_evidence(config):
    s = server(config)
    r = claim(s)
    r['derived_from'] = ['unknown']
    assert (await s.call_tool('propose', dict(kind='belief', record=r)))['failed_check'] == 'unknown_record'
    from test_t4 import capture
    r['derived_from'] = [capture(s, status='generated')['id']]
    assert (await s.call_tool('propose', dict(kind='belief', record=r)))['failed_check'] == 'not_delivered'


@pytest.mark.asyncio
async def test_unrestricted_token(config):
    s = server(config)
    a = s.recall('nothing', include_superseded=True)
    r = proposal('belief', [])['record']
    r.update(claim_type='absence', null_token=a['null_token'])
    r['content']['space'] = dict(ledgers=['beliefs'], kinds=['belief'], since='2026-01-01T00:00:00Z', include_superseded=True)
    assert 'id' in await s.call_tool('propose', dict(kind='belief', record=r))
    r['content']['space']['kinds'] = ['unknown_kind']
    assert (await s.call_tool('propose', dict(kind='belief', record=r)))['failed_check'] == 'space_mismatch'
