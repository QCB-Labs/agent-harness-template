import asyncio
import json
import time
import hashlib
import httpx
import pytest
from test_review73_auth import setup, signed
from mind_server.auth import LoginError, identity

async def initialize(client, token):
    r=await client.post('/mcp',headers={'Authorization':'Bearer '+token,'Accept':'application/json, text/event-stream'},json=dict(jsonrpc='2.0',id=1,method='initialize',params={'protocolVersion':'2025-11-25','capabilities':{},'clientInfo':{'name':'test','version':'1'}}))
    assert r.status_code==200, r.text
    return r.headers['mcp-session-id']

@pytest.mark.asyncio
@pytest.mark.parametrize('ending',['eviction','expiry'])
async def test_real_stream_and_idle_transport_end(config, ending):
    s,key=setup(config)
    if ending=='expiry': s.config.auth.session_seconds=1
    app=s.streamable_http_app()
    try:
        async with s.session_manager.run():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1:8000') as c:
                token=s.sessions.open(signed(s,key))['session']
                tid=await initialize(c,token)
                idle=await initialize(c,token)
                started=asyncio.Event(); closed=asyncio.Event(); messages=[]
                received=False
                async def receive():
                    nonlocal received
                    if not received:
                        received=True
                        return dict(type='http.request',body=b'',more_body=False)
                    await asyncio.Event().wait()
                async def send(message):
                    messages.append(message)
                    if message['type']=='http.response.start': started.set()
                scope=dict(type='http',asgi={'version':'3.0'},http_version='1.1',method='GET',scheme='http',path='/mcp',raw_path=b'/mcp',query_string=b'',server=('localhost',80),client=('127.0.0.1',1),headers=[(b'host',b'127.0.0.1:8000'),(b'authorization',('Bearer '+token).encode()),(b'mcp-session-id',tid.encode()),(b'accept',b'text/event-stream')])
                task=asyncio.create_task(app(scope,receive,send))
                await asyncio.wait_for(started.wait(),2)
                if ending=='eviction':
                    newer=[s.sessions.open(signed(s,key))['session'] for _ in range(8)][-1]
                else: newer=None
                await asyncio.wait_for(task,3)
                await asyncio.sleep(.05)
                assert tid not in s.session_manager._server_instances
                assert idle not in s.session_manager._server_instances
                with pytest.raises(LoginError): s.sessions.authenticate('Bearer '+token)
                if newer:
                    r=await c.get('/mcp',headers={'Authorization':'Bearer '+newer,'mcp-session-id':tid,'Accept':'text/event-stream'})
                    assert r.status_code==401
    finally: s.store.close()

@pytest.mark.asyncio
async def test_revoked_dispatch_and_shared_capture(config, monkeypatch):
    s,key=setup(config)
    try:
        a=s.sessions.open(signed(s,key))['session']; context,_=s.sessions.authenticate('Bearer '+a)
        pending=asyncio.get_running_loop().create_future(); s.capture_pending[pending] = config.session.wake
        stamp=identity.set(context)
        t=asyncio.create_task(s.call_tool('whoami',{}))
        await asyncio.sleep(.02)
        for _ in range(8): s.sessions.open(signed(s,key))
        t.cancel()
        with pytest.raises(asyncio.CancelledError): await t
        assert not pending.cancelled()
        pending.set_result(None); s.capture_pending.clear()
        before=s.store.root.joinpath('observations.jsonl').read_bytes()
        result=await s.call_tool('observe',{'raw':'must never land'})
        assert result.get('failed_check')=='unauthenticated'
        assert s.store.root.joinpath('observations.jsonl').read_bytes()==before
        identity.reset(stamp)
    finally: s.store.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('inside',[False,True])
async def test_dispatch_revocation_boundary(config, monkeypatch, inside):
    from test_t8_wake import records
    s,key=setup(config)
    try:
        token=s.sessions.open(signed(s,key))['session']
        caller,_=s.sessions.authenticate('Bearer '+token)
        stamp=identity.set(caller)
        def revoke():
            for _ in range(8): s.sessions.open(signed(s,key))
        if inside:
            original=s.observe
            def observe(**args):
                revoke()
                return original(**args)
            monkeypatch.setattr(s,'observe',observe)
        else:
            original=s.list_tools
            async def tools():
                result=await original()
                revoke()
                await asyncio.sleep(0)
                return result
            monkeypatch.setattr(s,'list_tools',tools)
        result=await s._transport_call('observe',{'raw':'boundary-marker'})
        landed=[r for r in records(s,'observations') if r.get('content',{}).get('raw')=='boundary-marker']
        if inside:
            assert len(landed)==1
            assert any(landed[0]['id'] in r.get('landed',[]) for r in records(s,'audit') if r.get('call')=='observe')
        else:
            assert result.isError and result.structuredContent['failed_check']=='unauthenticated'
            assert not landed
        identity.reset(stamp)
    finally: s.store.close()

@pytest.mark.asyncio
async def test_other_caller_and_ingest_survive(config):
    from mind_server.capture_http import add_key
    s,key=setup(config)
    try:
        ingest_key=add_key(config,'test'); app=s.streamable_http_app()
        a=s.sessions.open(signed(s,key))['session']; b=s.sessions.open(signed(s,key))['session']
        ca,_=s.sessions.authenticate('Bearer '+a); cb,_=s.sessions.authenticate('Bearer '+b)
        entered=asyncio.Event(); release=asyncio.Event()
        async def body():
            entered.set(); await release.wait()
            yield json.dumps(dict(server_id=s.sessions.server_id,channel='tool:fixture.read',source={'kind':'site'},event=dict(client='fixture',conversation='c',call='one',part=0),raw='capture',status='delivered',route='hook')).encode()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1:8000') as c:
            ingest=asyncio.create_task(c.post('/ingest',headers={'Authorization':'Bearer '+ingest_key},content=body()))
            await entered.wait()
            stamp=identity.set(ca); ta=asyncio.create_task(s.call_tool('whoami',{})); identity.reset(stamp)
            stamp=identity.set(cb); tb=asyncio.create_task(s.call_tool('whoami',{})); identity.reset(stamp)
            await asyncio.sleep(.02)
            for _ in range(7): s.sessions.open(signed(s,key))
            ta.cancel()
            with pytest.raises(asyncio.CancelledError): await ta
            assert all(not f.cancelled() for f in s.capture_pending)
            release.set()
            assert (await ingest).status_code==200
            assert not (await tb).get('refused')
    finally: s.store.close()


@pytest.mark.asyncio
async def test_mcp_transport_cannot_change_conversation(config):
    server, key = setup(config)
    app = server.streamable_http_app()
    try:
        async with server.session_manager.run():
            token = server.sessions.open(signed(server, key))['session']
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                         base_url='http://127.0.0.1:8000',
                                         headers={'X-Mind-Conversation': 'old'}) as client:
                transport = await initialize(client, token)
                response = await client.post('/mcp', headers={
                    'Authorization': 'Bearer ' + token, 'MCP-Session-Id': transport,
                    'X-Mind-Conversation': 'new', 'Accept': 'application/json, text/event-stream'},
                    json=dict(jsonrpc='2.0', id=2, method='tools/list'))
                assert response.status_code == 401
    finally:
        server.store.close()
