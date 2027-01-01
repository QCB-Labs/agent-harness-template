import json
from pathlib import Path
from mind_server.server import MindServer
from mind_server.capture_http import register
from mind_server.sweep import sweep, drain
from test_t8_wake import records


def test_equal_length_transcript_replacement_resweeps_replays(config, tmp_path):
    config.capture.sweeper = 'fixture'
    config.capture.transcripts = str(tmp_path)
    config.ingest.keys['test'].can = ['wake']
    path = tmp_path/'transcript.jsonl'
    def line(step, call, result):
        return (json.dumps(dict(step=step, call=call, tool='fixture.read', result=result))+'\n').encode()
    first = line(1,'one','old') + line(2,'two','two')
    second = line(1,'one','new') + line(2,'new','new')
    assert len(first) == len(second)
    path.write_bytes(first)
    server = MindServer(config)
    try:
        register(server.store, 'test',dict(wake=config.session.wake, conversation='c', client='fixture',transcript=str(path)))
        assert sweep(server.store, config.session.wake) == []
        cursor = json.loads((Path(config.paths.state)/'cursors.json').read_bytes())['c']
        assert cursor['prefix_sha256']
        path.write_bytes(second)
        gaps = sweep(server.store, config.session.wake)
        assert any(g['reason'] == 'transcript_changed' for g in gaps)
        observations = [r for r in records(server,'observations') if r.get('event')]
        assert {r['event']['call'] for r in observations} == {'one','two','new'}
        assert len(observations) == 3
        result = drain(server.store)
        assert result['capture'] == 'incomplete' and result['replayed'] >= 1
        assert not records(server,'refusals')
    finally:
        server.store.close()
