import pytest
from mind_server.server import MindServer
from mind_server.observations import trusted_ingest
from mind_server.capture import rebuild

@pytest.mark.parametrize('status,raw,expected', [('missing_result',None,'delivered'),('failed','error','failed')])
def test_post_confirms_boundary(config,status,raw,expected):
    server=MindServer(config)
    try:
        body=dict(channel='tool:fixture.read',source={'kind':'site'},event=dict(client='antigravity',conversation='c',call='real',part=0),step=2)
        first=trusted_ingest(server.store,**body,raw='answer',status='generated',route='boundary')
        post=trusted_ingest(server.store,**body,raw=raw,status=status,route='hook')
        assert post['id']==first['id']
        assert rebuild(server.store)[first['id']]['status']==expected
        assert len(rebuild(server.store))==1
    finally:
        server.store.close()

@pytest.mark.parametrize('transcript_exists', [True,False])
def test_propose_sweeps_cited_conversation(config,tmp_path,transcript_exists):
    import json
    from mind_server.capture_http import register
    from mind_server.store import Refused
    config.capture.sweeper='antigravity'
    config.layers.L2=True
    config.ingest.keys['test'].can=['wake']
    path=tmp_path/'transcript.jsonl'
    path.write_text(('\n'.join(json.dumps(r) for r in [dict(step_index=1,type='PLANNER_RESPONSE',tool_calls=[dict(name='fixture.read',args={})]),dict(step_index=2,type='GENERIC',content='answer')])+'\n') if transcript_exists else '')
    server=MindServer(config)
    try:
        register(server.store,'test',dict(client='antigravity',conversation='c',wake=1,transcript=str(path)))
        first=trusted_ingest(server.store,channel='tool:fixture.read',source={'kind':'site'},event=dict(client='antigravity',conversation='c',call='real',part=0),step=2,raw='answer',status='generated',route='boundary')
        record=dict(domain=['world'],derived_from=[first['id']],provenance=dict(type='interpretation',source={'kind':'self'}),content={'reading':'answer'})
        if transcript_exists:
            assert 'id' in server.propose('percept',record)
        else:
            with pytest.raises(Refused) as refused:
                server.propose('percept',record)
            assert refused.value.check=='not_delivered'
    finally:
        server.store.close()
