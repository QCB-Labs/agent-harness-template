"""Brief 77 fix 3: recent_observations says what can be cited.

Rehearsal 1: the model cited the echo's empty placeholder (no_content) before finding
the result. A placeholder is now citable: false, and points to the observation that
resolved it.
"""
import pytest
from mind_server.server import MindServer
from mind_server.capture_http import register
from mind_server.observations import trusted_ingest


@pytest.mark.asyncio
async def test_placeholder_points_to_its_result_and_only_the_result_is_citable(config):
    config.ingest.keys['test'].can = ['wake']
    server = MindServer(config)
    try:
        register(server.store, 'test', dict(client='antigravity', conversation='c', wake=config.session.wake,
                                            transcript='t'))
        event = dict(client='antigravity', conversation='c', call='echo', part=0)
        placeholder = trusted_ingest(server.store, channel='tool:fixture.read', source={'kind': 'site'}, event=event,
                                     step=6, raw=None, status='missing_result', route='hook')
        result = trusted_ingest(server.store, channel='tool:fixture.read', source={'kind': 'site'}, event=event,
                                step=6, raw='echo: café ☕', status='delivered', route='sweep')
        answer = await server.call_tool('recent_observations', {})
        entries = {e['id']: e for e in answer['entries']}
        hole, found = entries[placeholder['id']], entries[result['id']]
        assert hole['citable'] is False and hole['resolved_by'] == result['id']
        assert found['citable'] is True and 'resolved_by' not in found
        unresolved_event = dict(client='antigravity', conversation='c', call='later', part=0)
        waiting = trusted_ingest(server.store, channel='tool:fixture.read', source={'kind': 'site'},
                                 event=unresolved_event, step=8, raw=None, status='missing_result', route='hook')
        entries = {e['id']: e for e in (await server.call_tool('recent_observations', {}))['entries']}
        assert entries[waiting['id']]['citable'] is False and 'resolved_by' not in entries[waiting['id']]
    finally:
        server.store.close()
