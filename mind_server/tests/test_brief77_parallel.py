"""Brief 77 fix 1: a planner step with several calls owns that many result steps.

Shape taken from rehearsal 1 (10 Dec, the real Antigravity client): at step 7 the
model called mind.recent_observations and read_file together; their results are
steps 8 and 9, in call order, and the read_file hook carried step 9.
"""
import json
from mind_server.server import MindServer
from mind_server.capture_http import register
from mind_server.capture import rebuild, key
from mind_server.observations import trusted_ingest
from mind_server.sweep import sweep


def _write(tmp_path):
    folder = tmp_path / 'conversation'
    (folder / 'logs').mkdir(parents=True)
    rows = [
        dict(step_index=5, type='PLANNER_RESPONSE', tool_calls=[dict(name='fixture.read', args={'text': 'one'})]),
        dict(step_index=6, type='GENERIC', content='Created At: x\nCompleted At: y\necho one'),
        dict(step_index=7, type='PLANNER_RESPONSE', tool_calls=[
            dict(name='call_mcp_tool', args={'ServerName': 'mind', 'ToolName': 'recent_observations', 'Arguments': {}}),
            dict(name='fixture.read', args={'Path': 'C:/fixture/propose.json'})]),
        dict(step_index=8, type='GENERIC', content='{"entries": []}'),
        dict(step_index=9, type='GENERIC', content='Created At: x\nCompleted At: y\nthe propose description'),
    ]
    transcript = folder / 'logs' / 'transcript_full.jsonl'
    transcript.write_text('\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')
    (folder / 'steps' / '9').mkdir(parents=True)
    (folder / 'steps' / '9' / 'output.txt').write_text('Created At: x\nCompleted At: y\nthe propose description',
                                                         encoding='utf-8')
    return transcript


def test_two_calls_in_one_step_both_read_in_call_order(config, tmp_path):
    config.capture.sweeper = 'antigravity'
    config.ingest.keys['test'].can = ['wake']
    transcript = _write(tmp_path)
    server = MindServer(config)
    try:
        register(server.store, 'test', dict(client='antigravity', conversation='c', wake=1, transcript=str(transcript)))
        first = dict(client='antigravity', conversation='c', call='call-echo', part=0)
        second = dict(client='antigravity', conversation='c', call='call-read', part=0)
        for event, step in ((first, 6), (second, 9)):
            trusted_ingest(server.store, channel='tool:fixture.read', source={'kind': 'site'}, event=event,
                           step=step, raw=None, status='missing_result', route='hook')
        sweep(server.store, 1)
        assert server.store.event_index[key(first)][0]['status'] == 'delivered'
        assert server.store.event_index[key(second)][0]['status'] == 'delivered'
        landed = [row for row in rebuild(server.store).values() if not row['content'].get('missing')]
        texts = sorted(row['content'].get('raw') for row in landed)
        assert texts == ['echo one', 'the propose description']  # the mind call landed nothing
    finally:
        server.store.close()
