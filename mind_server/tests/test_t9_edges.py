import hashlib
import json
from pathlib import Path
import httpx
import pytest
from mind_server.server import MindServer
from mind_server.observations import ingest
from mind_server.state import read_state,ledger_rows

def body(**changes):
    request=dict(key='test',channel='tool:fixture.read',source={'kind':'site'},raw='payload',event=dict(client='fixture',conversation='c',call='1',part=0),status='delivered',route='hook')
    request.update(changes); return request

def test_embedded_observation_suffix_is_content():
    from mind_server.capture import payload_hash
    raw=b'xobservation: obs_0123456789abcdef'
    assert payload_hash(raw)==hashlib.sha256(raw).hexdigest()

def test_interrupted_backup_copy_can_finish(config):
    from mind_server.torn import repair
    server=MindServer(config); path=server.store.root/'observations.jsonl'; offset=path.stat().st_size; fragment=b'{interrupted'
    with path.open('ab') as stream: stream.write(fragment)
    directory=Path(config.paths.state)/'torn'; directory.mkdir(parents=True)
    destination=directory/f'observations-{offset}-{hashlib.sha256(fragment).hexdigest()}.bin'; destination.write_bytes(fragment[:3])
    try:
        repair(server.store)
        assert destination.read_bytes()==fragment
        assert list(ledger_rows(path))==[]
    finally: server.store.close()

def test_resolution_split_write_is_recovered(config,monkeypatch):
    from mind_server import capture
    server=MindServer(config)
    placeholder=ingest(server.store,**body(status='missing_result',raw=None))
    real=capture.change_status
    def crash(*args,**kwargs): raise OSError('fixture crash after durable result')
    with monkeypatch.context() as patch:
        patch.setattr(capture,'change_status',crash)
        with pytest.raises(OSError): ingest(server.store,**body())
    server.store.close(); server=MindServer(config)
    try:
        state,_=read_state(server.store)
        assert state[placeholder['id']]['status']=='delivered'
        result=ingest(server.store,**body())
        assert result['outcome']=='duplicate'
        records=list(ledger_rows(server.store.root/'observations.jsonl'))
        assert len([r for r in records if r.get('of')==placeholder['id']])==1
    finally: server.store.close()

@pytest.mark.asyncio
async def test_refused_transition_wire_shape(config):
    from mind_server.capture_http import add_key
    server=MindServer(config); token=add_key(config,'test')
    first=ingest(server.store,**body())
    variant=ingest(server.store,**body(raw='variant'))
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.streamable_http_app()),base_url='http://test') as client:
            for raw, expected in [('payload',first),('variant',variant)]:
                request=body(status='generated',raw=raw); request.pop('key'); request['server_id']=server.sessions.server_id
                result=await client.post('/ingest',json=request,headers={'Authorization':'Bearer '+token})
                assert result.json()['id']==expected['id']
                assert result.json()['outcome']=='refused_transition'
        assert len(list(ledger_rows(server.store.root/'refusals.jsonl')))==2
    finally: server.store.close()


@pytest.mark.asyncio
async def test_seal_waits_for_http_body(config):
    import asyncio
    from mind_server.capture_http import add_key
    server=MindServer(config); token=add_key(config,'test'); started=asyncio.Event(); release=asyncio.Event()
    request=body(); request.pop('key'); request['server_id']=server.sessions.server_id; data=json.dumps(request).encode()
    async def content():
        yield data[:10]
        started.set()
        await release.wait()
        yield data[10:]
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.streamable_http_app()),base_url='http://test') as client:
            pending=asyncio.create_task(client.post('/ingest',content=content(),headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'}))
            await asyncio.wait_for(started.wait(),5)
            seal=asyncio.create_task(server.call_tool('seal',dict(keep=[],learned='fixture',not_owed='fixture')))
            await asyncio.sleep(0)
            waiting=not seal.done()
            release.set()
            await asyncio.wait_for(asyncio.gather(pending,seal),5)
            assert waiting
    finally:
        release.set()
        server.store.close()
