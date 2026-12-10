"""Astra's re-check of brief 76: an ignored tool must never hold the sweep waiting for a hook."""
import json
from mind_server.server import MindServer
from mind_server.capture_http import register
from mind_server.capture import rebuild, key
from mind_server.observations import trusted_ingest
from mind_server.sweep import sweep


def test_unhooked_ignored_step_does_not_block_later_result(config, tmp_path):
    config.capture.sweeper = 'antigravity'
    config.capture.ignore_tools = list(config.capture.ignore_tools) + ['quiet.tool']
    config.ingest.keys['test'].can = ['wake']
    transcript = tmp_path / 'transcript.jsonl'
    rows = [dict(step_index=1, type='PLANNER_RESPONSE', tool_calls=[dict(name='quiet.tool', args={})]),
            dict(step_index=2, type='GENERIC', content='ignored answer'),
            dict(step_index=3, type='PLANNER_RESPONSE', tool_calls=[dict(name='fixture.read', args={})]),
            dict(step_index=4, type='GENERIC', content='wanted answer')]
    transcript.write_text('\n'.join(json.dumps(row) for row in rows) + '\n')
    server = MindServer(config)
    try:
        register(server.store, 'test', dict(client='antigravity', conversation='c', wake=1, transcript=str(transcript)))
        event = dict(client='antigravity', conversation='c', call='real', part=0)
        trusted_ingest(server.store, channel='tool:fixture.read', source={'kind': 'site'}, event=event,
                       step=4, raw=None, status='missing_result', route='hook')
        sweep(server.store, 1)  # during the wake: no fallback
        assert server.store.event_index[key(event)][0]['status'] == 'delivered'
        landed = [row for row in rebuild(server.store).values() if not row['content'].get('missing')]
        assert len(landed) == 1  # the ignored step lands nothing
    finally:
        server.store.close()
