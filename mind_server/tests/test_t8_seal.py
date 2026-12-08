import json
from pathlib import Path
import threading
import pytest
from mind_server.server import MindServer
from mind_server.state import ledger_rows
from mind_server.integrity import digest
from mind_server import sealing
from test_t7 import matter


def rows(server, name):
    return list(ledger_rows(server.store.root / (name + '.jsonl')))


@pytest.mark.asyncio
async def test_seal_order_offsets_and_audit(config, monkeypatch):
    config.layers.L2 = True
    server = MindServer(config)
    order = []
    original = server.store.append
    def append(ledger, record, prefix, **kwargs):
        order.append(record['kind'])
        return original(ledger, record, prefix, **kwargs)
    monkeypatch.setattr(server.store, 'append', append)
    def drained(store):
        order.append('drain')
        return {'capture': 'unavailable'}
    monkeypatch.setattr(sealing, 'drain', drained)
    result = await server.call_tool('seal', dict(keep=[matter('thread')], learned='learned', not_owed='no debts'))
    assert order == ['drain', 'thread', 'manifest', 'observation']
    manifest = rows(server, 'manifests')[-1]
    assert manifest['previous'] is None
    assert set(manifest['ledgers']) == {p.stem for p in server.store.root.glob('*.jsonl')} - {'manifests'}
    assert 'audit' in manifest['ledgers']
    for name, entry in manifest['ledgers'].items():
        data = (server.store.root / (name + '.jsonl')).read_bytes()[:entry['offset']]
        assert digest(data) == entry['sha256']
    obs = rows(server, 'observations')[-1]
    assert obs['content']['seal']['drained'] == {'capture': 'unavailable'}
    assert not obs['external_origin'] and obs['route'] == 'server' and obs['status'] == 'delivered'
    assert obs['provenance']['source']['kind'] == 'self'
    audit = rows(server, 'audit')[-1]
    assert audit['call'] == 'seal'
    assert audit['landed'] == result['kept'] + [result['manifest'], result['seal']]
    assert sum(r.get('call') == 'seal' for r in rows(server, 'audit')) == 1
    assert manifest['closing']['learned'] == 'learned'
    assert manifest['closing']['not_owed'] == 'no debts'
    server.store.close()


@pytest.mark.asyncio
async def test_partial_keep_refusal(config):
    config.layers.L2 = True
    server = MindServer(config)
    good = matter('thread')
    bad = matter('thread')
    del bad['record']['content']['default_if_untouched']
    answer = await server.call_tool('seal', dict(keep=[good, bad], learned='words', not_owed='NONE', checked='promises'))
    assert answer['failed_check'] == 'keep_refused' and 'keep[1]' in answer['reason'] and 'no_default' in answer['reason']
    assert not (server.store.root / 'manifests.jsonl').exists()
    assert len(rows(server, 'threads')) == 1
    audit = rows(server, 'audit')[-1]
    assert audit['landed'] == [rows(server, 'threads')[0]['id']]
    assert len(audit['refused']) == 1
    assert sum(r.get('call') == 'seal' for r in rows(server, 'audit')) == 1
    server.store.close()


@pytest.mark.asyncio
async def test_none_second_seal_and_chain(config):
    server = MindServer(config)
    args = dict(keep=[], learned='words', not_owed='NONE')
    assert (await server.call_tool('seal', args))['failed_check'] == 'not_owed_unchecked'
    args.update(checked='open matters', emergency=True)
    first = await server.call_tool('seal', args)
    assert rows(server, 'observations')[-1]['content']['seal']['emergency']
    assert (await server.call_tool('seal', args))['failed_check'] == 'already_sealed'
    prior = (server.store.root / 'manifests.jsonl').read_bytes().splitlines(keepends=True)[-1]
    config.session.wake += 1
    second = await server.call_tool('seal', args)
    assert second['manifest'] != first['manifest']
    assert rows(server, 'manifests')[-1]['previous'] == digest(prior)
    server.store.close()
    server = MindServer(config)
    assert (await server.call_tool('seal', args))['failed_check'] == 'already_sealed'
    server.store.close()


def test_waiting_write_belongs_to_next_checkpoint(config, monkeypatch):
    server = MindServer(config)
    entered, release, started, done = [threading.Event() for _ in range(4)]
    original = sealing.checkpoint
    def checkpoint(*args, **kwargs):
        entered.set()
        assert release.wait(10)
        return original(*args, **kwargs)
    monkeypatch.setattr(sealing, 'checkpoint', checkpoint)
    errors = []
    def seal():
        try:
            server.seal([], 'words', 'no debts')
        except Exception as error:
            errors.append(error)
    def writer():
        started.set()
        server.store.append('events', dict(kind='event', note='waiting'), 'evt_')
        done.set()
    a = threading.Thread(target=seal)
    b = threading.Thread(target=writer)
    a.start()
    assert entered.wait(10)
    b.start()
    assert started.wait(10) and not done.wait(.05)
    release.set()
    a.join(10)
    b.join(10)
    assert not a.is_alive() and not b.is_alive() and not errors
    first = rows(server, 'manifests')[-1]
    offset = first['ledgers']['events']['offset']
    path = server.store.root / 'events.jsonl'
    assert b'waiting' not in path.read_bytes()[:offset]
    assert b'waiting' in path.read_bytes()[offset:]
    config.session.wake += 1
    server.seal([], 'more', 'no debts')
    assert rows(server, 'manifests')[-1]['ledgers']['events']['offset'] == path.stat().st_size
    server.store.close()


@pytest.mark.asyncio
async def test_keep_episode_links_in_audit(config):
    from test_t4 import proposal
    config.layers.L2 = True
    server = MindServer(config)
    observation = server.observe(raw='data')['id']
    percept = server.propose(**proposal('percept', [observation]))['id']
    result = await server.call_tool('seal', dict(keep=[proposal('episode', [percept])],
                                               learned='words', not_owed='no debts'))
    links = [r['id'] for r in rows(server, 'links') if r['from'] == result['kept'][0]]
    assert links
    assert rows(server, 'audit')[-1]['landed'] == result['kept'] + links + [result['manifest'], result['seal']]
    server.store.close()


@pytest.mark.asyncio
async def test_integrity_not_layer_gated(config):
    config.layers.L1 = config.layers.L2 = config.layers.L3 = False
    server = MindServer(config)
    result = await server.call_tool('seal', dict(keep=[], learned='words', not_owed='no debts'))
    assert result['seal']
    assert rows(server, 'observations')[-1]['content']['seal']['manifest'] == result['manifest']
    server.store.close()
