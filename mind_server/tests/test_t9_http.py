import json
from pathlib import Path
import httpx
import pytest
from mind_server.server import MindServer
from mind_server.config import Config

@pytest.mark.asyncio
@pytest.mark.parametrize('case', ['no_key', 'wrong_key', 'channel', 'source', 'self', 'wake', 'wake_denied', 'schema', 'integrity', 'tools'])
async def test_capture_http(config, case):
    from mind_server.capture_http import add_key
    config.ingest.keys['test'].can = ['wake']
    server = MindServer(config)
    token = add_key(config, 'test')
    app = server.streamable_http_app()
    headers = {'Authorization': 'Bearer ' + token}
    body = dict(channel='memory', source={'kind': 'unknown'}, raw='result', event=dict(client='fixture', conversation='c', call='1', part=0), status='delivered', route='hook')
    before = {p.name:p.read_bytes() for p in server.store.root.glob('*.jsonl')}
    expected = 200
    path = '/ingest'
    if case == 'no_key': headers = {}; expected = 401
    if case == 'wrong_key': headers['Authorization'] = 'Bearer wrong'; expected = 401
    if case == 'channel': body['channel'] = 'forbidden'; expected = 403
    if case == 'source': body['source'] = {'kind':'operator'}; expected = 403
    if case == 'self': body['channel'] = 'tool:mind.recall'; expected = 403
    if case in ('wake','wake_denied'):
        path='/wake'; body=dict(wake=config.session.wake, conversation='c', client='fixture', transcript='fixture.jsonl')
        if case == 'wake_denied': config.ingest.keys['test'].can=[]; expected=403
    if case == 'schema': body['extra']=1; expected=400
    if case == 'integrity': server.store.integrity_failed=True; expected=503
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
            result=await client.post(path, json=dict(body, server_id=server.sessions.server_id), headers=headers)
        assert result.status_code == expected
        if case=='self': assert result.json()['failed_check']=='no_self_capture'
        if case=='tools':
            from mind_server.observations import ingest
            same=ingest(server.store,key='test',**body)
            assert same['id']==result.json()['id'] and same['outcome']=='duplicate'
        after={p.name:p.read_bytes() for p in server.store.root.glob('*.jsonl')}
        if case == 'integrity': assert after==before
        if expected==401:
            assert after['audit.jsonl']!=before['audit.jsonl']
            assert all(after[n]==b for n,b in before.items() if n!='audit.jsonl')
        if expected in (400,403): assert after['refusals.jsonl']!=before['refusals.jsonl']
        if case == 'wake': assert json.loads((Path(config.paths.state)/'wakes.json').read_bytes())['c']['wake']==config.session.wake
        assert not {'ingest','wake'} & {t.name for t in await server.list_tools()}
    finally:
        server.store.close()

@pytest.mark.parametrize('own',[True,False])
def test_memory_tool_config(config, own):
    data=config.model_dump(); data['memory_tools']=['harness.recall']; data['channels']['tool:harness.recall']={'domain':['self'],'own':own}
    if own:
        with pytest.raises(ValueError,match='own'): Config.model_validate(data)
    else:
        assert not Config.model_validate(data).channels['tool:harness.recall'].own
