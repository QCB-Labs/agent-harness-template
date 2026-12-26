"""Brief 77 fix 2: a write takes the wake its registration gave, not the adapter's start-up guess.

Rehearsal 1 showed the adapter and its server outlive a conversation (Antigravity keeps
MCP servers running). The server already follows each new /wake registration; these
tests pin that down across wakes, and cover a server restarted mid-wake with a stale
configured wake (the adapter's start-up number), whose conversation is not registered again.
"""
import pytest
from mind_server.server import MindServer
from mind_server.capture_http import register
from mind_server.state import ledger_rows


def _wake_of(server, observation_id):
    path = server.store.root / 'observations.jsonl'
    return next(r['author']['wake'] for r in ledger_rows(path) if r.get('id') == observation_id)


@pytest.mark.asyncio
async def test_one_long_lived_server_stamps_each_wake_with_its_own_number(config, tmp_path):
    config.ingest.keys['test'].can = ['wake']
    config.session.wake = 474
    server = MindServer(config)
    try:
        register(server.store, 'test', dict(client='antigravity', conversation='c474', wake=474, transcript='t1'))
        first = await server.call_tool('observe', {'raw': 'in wake 474'})
        seal = dict(keep=[], learned='474', not_owed='NONE', checked='a test owes nothing')
        assert 'manifest' in await server.call_tool('seal', seal)
        register(server.store, 'test', dict(client='antigravity', conversation='c475', wake=475, transcript='t2'))
        second = await server.call_tool('observe', {'raw': 'in wake 475'})
        assert _wake_of(server, first['id']) == 474
        assert _wake_of(server, second['id']) == 475
    finally:
        server.store.close()


@pytest.mark.asyncio
async def test_restart_mid_wake_resumes_the_registered_wake_not_the_stale_default(config):
    config.ingest.keys['test'].can = ['wake']
    config.session.wake = 474
    server = MindServer(config)
    register(server.store, 'test', dict(client='antigravity', conversation='c475', wake=475, transcript='t2'))
    server.store.close()
    config.session.wake = 474  # what a long-lived adapter would hand a restarted server
    server = MindServer(config)
    try:
        assert config.session.wake == 475
        observed = await server.call_tool('observe', {'raw': 'after the restart'})
        assert _wake_of(server, observed['id']) == 475
    finally:
        server.store.close()


def test_a_sealed_registration_is_not_resumed(config):
    import asyncio
    config.ingest.keys['test'].can = ['wake']
    config.session.wake = 474
    server = MindServer(config)
    register(server.store, 'test', dict(client='antigravity', conversation='c474', wake=474, transcript='t1'))
    asyncio.run(server.call_tool('seal', dict(keep=[], learned='x', not_owed='NONE', checked='a test owes nothing')))
    server.store.close()
    config.session.wake = 473
    server = MindServer(config)
    try:
        assert config.session.wake == 473  # 474 is sealed, so nothing open to resume
        config.session.wake = 900  # A later configured default cannot override a trusted registration.
        register(server.store, 'test', dict(client='antigravity', conversation='c475', wake=475, transcript='t2'))
        assert (config.session.wake, config.session.session) == (475, 'c475')
    finally:
        server.store.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('default', [475, 476])
async def test_restart_resumes_registration_with_equal_or_larger_default(config, default):
    config.ingest.keys['test'].can = ['wake']
    server = MindServer(config)
    register(server.store, 'test', dict(client='antigravity', conversation='c475', wake=475, transcript='t'))
    server.store.close()
    config.session.wake = default
    config.session.session = 'configured-default'
    server = MindServer(config)
    try:
        assert config.session.wake == 475
        assert config.session.session == 'c475'
        observed = await server.call_tool('observe', {'raw': 'resumed'})
        assert _wake_of(server, observed['id']) == 475
    finally:
        server.store.close()
