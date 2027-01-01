import json
import pytest
from mind_server.server import MindServer
from mind_server.capture_http import register
from mind_server.capture import rebuild, key
from mind_server.observations import trusted_ingest
from mind_server.sweep import sweep, drain

@pytest.mark.parametrize('fallback', [False,True])
def test_sweep_before_hook_identity(config,tmp_path,fallback):
    config.capture.sweeper='antigravity'
    config.ingest.keys['test'].can=['wake']
    transcript=tmp_path/'transcript.jsonl'
    transcript.write_text('\n'.join(json.dumps(row) for row in [dict(step_index=1,type='PLANNER_RESPONSE',tool_calls=[dict(name='fixture.read',args={})]),dict(step_index=2,type='GENERIC',content='answer')])+'\n')
    server=MindServer(config)
    try:
        register(server.store,'test',dict(client='antigravity',conversation='c',wake=1,transcript=str(transcript)))
        if fallback:
            drain(server.store,1)
            assert len(rebuild(server.store))==1
        else:
            sweep(server.store,1)
            assert len(rebuild(server.store))==0
        event=dict(client='antigravity',conversation='c',call='real',part=0)
        trusted_ingest(server.store,channel='tool:fixture.read',source={'kind':'site'},event=event,step=2,raw=None,status='missing_result',route='hook')
        sweep(server.store,1)
        records=rebuild(server.store)
        assert len([row for row in records.values() if not row['content'].get('missing')])==1
        assert len([row for row in records.values() if row['content'].get('missing')]) == (0 if fallback else 1)
        assert server.store.event_index[key(event)][0]['status']=='delivered'
    finally:
        server.store.close()
