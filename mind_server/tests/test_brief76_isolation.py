import httpx
import pytest
from mind_server.server import MindServer
from mind_server.capture_http import add_key, authenticate
from mind_server.probes import probe_copy
from mind_server.config import load_config
from mind_server.writer import WriterLock

@pytest.mark.asyncio
@pytest.mark.parametrize('route', ['/wake','/ingest'])
@pytest.mark.parametrize('target', [None,'other'])
async def test_capture_requires_target(config,route,target):
    server=MindServer(config)
    try:
        token=add_key(config,'test')
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.streamable_http_app()),base_url='http://test') as client:
            body={} if target is None else dict(server_id=target)
            response=await client.post(route,headers={'Authorization':'Bearer '+token},json=body)
            assert response.status_code==403
            assert response.json()['failed_check']=='wrong_server'
    finally:
        server.store.close()

@pytest.mark.asyncio
async def test_probe_replaces_ingest_credentials(config,config_path,tmp_path):
    server=MindServer(config)
    old=add_key(config,'test')
    server.seal([],learned='source',not_owed='NONE',checked='none')
    server.store.close()
    with WriterLock(server.store.root):
        result=probe_copy(config,config_path,tmp_path/'copy')
    copied=MindServer(load_config(tmp_path/'copy/config.json'))
    try:
        assert authenticate(copied.store,'Bearer '+old) is None
        assert authenticate(copied.store,'Bearer '+result['ingest_keys']['test'])=='test'
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=copied.streamable_http_app()),base_url='http://test') as client:
            for route in ('/ingest','/wake'):
                for body in ({}, {'server_id':server.sessions.server_id}):
                    response=await client.post(route,headers={'Authorization':'Bearer '+result['ingest_keys']['test']},json=body)
                    assert response.status_code==403 and response.json()['failed_check']=='wrong_server'
                response=await client.post(route,headers={'Authorization':'Bearer '+old},json={'server_id':copied.sessions.server_id})
                assert response.status_code==401
    finally:
        copied.store.close()
