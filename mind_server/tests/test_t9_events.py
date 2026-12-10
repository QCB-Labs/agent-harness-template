import json
from concurrent.futures import ThreadPoolExecutor
import pytest
from mind_server.server import MindServer
from mind_server.observations import ingest
from mind_server.store import Refused
from mind_server.state import read_state, ledger_rows

def send(server, **changes):
    body=dict(key='test',channel='tool:fixture.read',source={'kind':'site'},raw='payload',event=dict(client='fixture',conversation='c',call='1',part=0),status='delivered',route='hook')
    body.update(changes)
    return ingest(server.store,**body)

def rows(server):
    return list(ledger_rows(server.store.root/'observations.jsonl'))

@pytest.mark.parametrize('payload', ['text','json','blob'])
def test_canonical_duplicates(config,payload):
    server=MindServer(config)
    try:
        raw='payload'; other='payload\nobservation: obs_0123456789abcdef'
        if payload=='json': raw='{"x": "\u00e9"}'; other=' {"observation_id":"obs_0123456789abcdef", "x":"\u00e9"} '
        if payload=='blob': config.limits.max_inline_bytes=1
        first=send(server,raw=raw)
        second=send(server,raw=other)
        assert first['id']==second['id'] and second['outcome']=='duplicate'
        assert len(rows(server))==1
        if payload=='blob':
            import hashlib
            assert send(server,raw=None,bytes_ref={'sha256':hashlib.sha256(raw.encode()).hexdigest()})['outcome']=='duplicate'
        server.store.close(); server=MindServer(config)
        assert send(server,raw=other)['outcome']=='duplicate'
    finally: server.store.close()

def test_two_calls_and_concurrent_one(config):
    server=MindServer(config)
    try:
        with ThreadPoolExecutor(max_workers=8) as pool:
            results=list(pool.map(lambda _:send(server),range(20)))
        assert sum(r['outcome']=='new' for r in results)==1
        assert len({r['id'] for r in results})==1
        second=send(server,event=dict(client='fixture',conversation='c',call='2',part=0))
        assert second['id']!=results[0]['id'] and len(rows(server))==2
        part=send(server,event=dict(client='fixture',conversation='c',call='1',part=1))
        assert part['id'] not in (second['id'],results[0]['id']) and len(rows(server))==3
    finally: server.store.close()

def test_variant_status_and_resolution(config):
    server=MindServer(config)
    try:
        first=send(server,status='generated')
        assert send(server)['outcome']=='status'
        variant=send(server,raw='different')
        assert variant['outcome']=='variant'
        assert send(server,raw='different')['outcome']=='variant_duplicate'
        state,_=read_state(server.store)
        assert state[first['id']]['status']=='delivered'
        assert state[variant['id']]['variant_of']==first['id']
        assert all(r['kind']!='status' for r in state.values())
        event=dict(client='fixture',conversation='c',call='missing',part=0)
        missing=send(server,raw=None,status='missing_result',event=event)
        resolved=send(server,raw='arrived',event=event)
        state,_=read_state(server.store)
        assert state[missing['id']]['content']=={'missing':True}
        assert state[missing['id']]['status']=='delivered'
        assert state[resolved['id']]['resolves']==missing['id']
        assert 'variant_of' not in state[resolved['id']]
        stale=send(server,raw=None,status='missing_result',event=event)
        assert stale==dict(id=missing['id'],outcome='duplicate')
        config.layers.L2=True
        from mind_server.proposals import propose
        from mind_server.queries import inspect, recent_observations
        from mind_server.recall import recall
        record=dict(domain=['self'],derived_from=[first['id']],content={'reading':'read'},provenance={'type':'interpretation','source':{'kind':'self'}})
        assert propose(server.store,'percept',record)['id']
        record['derived_from']=[missing['id']]
        with pytest.raises(Refused,match='no content'): propose(server.store,'percept',record)
        status_id=next(r['id'] for r in rows(server) if r['kind']=='status')
        with pytest.raises(Refused): inspect(server.store,status_id,1)
        assert all(e['id']!=status_id for e in recent_observations(server.store,20)['entries'])
        answer=recall(server.store,'',ledgers=['observations'])
        assert answer['space']['scanned']==4
        assert all(r['kind']=='observation' for r in answer['records'])
    finally: server.store.close()

@pytest.mark.parametrize('old',['generated','unconfirmed','missing_result','delivered','failed'])
@pytest.mark.parametrize('new',['generated','unconfirmed','missing_result','delivered','failed'])
def test_transition_matrix(config,old,new):
    from mind_server.capture import rebuild, change_status
    allowed={'generated':{'delivered','failed','unconfirmed'},'unconfirmed':{'delivered'},'missing_result':{'delivered','failed'},'delivered':set(),'failed':set()}
    server=MindServer(config)
    try:
        first=send(server,status='generated' if old=='unconfirmed' else old,raw=None if old=='missing_result' else 'payload')
        row=rebuild(server.store)[first['id']]
        if old=='unconfirmed': change_status(server.store,row,'unconfirmed','drain')
        before=len(rows(server))
        if new==old or new in row['seen']:
            assert change_status(server.store,row,new,'hook') is None
        elif new in allowed[old]:
            result=change_status(server.store,row,new,'hook')
            assert result['of']==first['id']
            assert change_status(server.store,row,new,'hook') is None
            assert len(rows(server))==before+1
        else:
            with pytest.raises(Refused,match='transition'): change_status(server.store,row,new,'hook')
            assert len(rows(server))==before
    finally: server.store.close()
