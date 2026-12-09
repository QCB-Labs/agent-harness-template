import asyncio
import base64
import hashlib
import json
import time
from pathlib import Path
import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from mind_server.server import MindServer
from mind_server.auth import register_key, LoginError


def setup(config):
    private = Ed25519PrivateKey.generate()
    register_key(config, base64.b64encode(private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode())
    return MindServer(config), private


def signed(server, private, challenge=None, label='mind-server.session.v1', agent=None, server_id=None):
    challenge = challenge or server.sessions.challenge()['challenge']
    message = f'{label}:{agent or server.config.agent}:{server_id or server.sessions.server_id}:{challenge}'.encode()
    return dict(challenge=challenge, signature=base64.b64encode(private.sign(message)).decode())


@pytest.mark.parametrize('bad', ['key', 'label', 'agent', 'server', 'expired', 'reused'])
def test_login_signature_refusals(config, bad):
    server, key = setup(config)
    try:
        body = signed(server, Ed25519PrivateKey.generate() if bad == 'key' else key,
                      **({'label':'1f916.message'} if bad == 'label' else {}),
                      **({'agent':'different'} if bad == 'agent' else {}),
                      **({'server_id':'different'} if bad == 'server' else {}))
        if bad == 'expired':
            from unittest.mock import patch
            now = time.monotonic()
            with patch('mind_server.auth.time.monotonic', return_value=now+61):
                with pytest.raises(LoginError) as caught:
                    server.sessions.open(body)
                assert caught.value.status == 401
            return
        if bad == 'reused':
            server.sessions.open(body)
        with pytest.raises(LoginError) as caught:
            server.sessions.open(body)
        assert caught.value.status == 401
    finally:
        server.store.close()


def test_bad_signature_preserves_challenge_and_atomic_open(config):
    from concurrent.futures import ThreadPoolExecutor
    server, key = setup(config)
    try:
        challenge = server.sessions.challenge()['challenge']
        with pytest.raises(LoginError):
            server.sessions.open(signed(server, Ed25519PrivateKey.generate(), challenge))
        body = signed(server, key, challenge)
        def attempt():
            try:
                return server.sessions.open(body)
            except LoginError as error:
                return error.status
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: attempt(), range(2)))
        assert sum(isinstance(r, dict) for r in results) == 1
        assert results.count(401) == 1
    finally:
        server.store.close()


def test_session_limits_restart_registration_and_audit(config):
    server, key = setup(config)
    try:
        public = base64.b64encode(key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()
        with pytest.raises(ValueError, match='replace'):
            register_key(config, public)
        register_key(config, public, True)
        tokens = [server.sessions.open(signed(server, key))['session'] for _ in range(9)]
        with pytest.raises(LoginError):
            server.sessions.authenticate('Bearer ' + tokens[0])
        context, _ = server.sessions.authenticate('Bearer ' + tokens[-1])
        assert context['session_hash'] == hashlib.sha256(tokens[-1].encode()).hexdigest()
        audit = (server.store.root / 'audit.jsonl').read_text()
        assert all(token not in audit for token in tokens)
        assert context['session_hash'] in audit and config.agent in audit
        server.store.close()
        server = MindServer(config)
        with pytest.raises(LoginError):
            server.sessions.authenticate('Bearer ' + tokens[-1])
    finally:
        server.store.close()


@pytest.mark.asyncio
async def test_auth_http_order_limits_and_binding(config):
    from mind_server.capture_http import add_key
    server, key = setup(config)
    ingest_key = add_key(config, 'test')
    # A small downstream ASGI app exercises binding and per-request context.
    from mind_server.auth import AuthApp, identity
    async def downstream(scope, receive, send):
        from starlette.responses import JSONResponse
        await JSONResponse(identity.get() or {}, headers={'mcp-session-id':'transport-one'})(scope, receive, send)
    app = AuthApp(downstream, server.sessions)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
            assert (await client.post('/mcp')).status_code == 401
            assert (await client.post('/mcp', headers={'Authorization':'Bearer wrong'})).status_code == 401
            assert (await client.post('/mcp', headers={'Authorization':'Bearer '+ingest_key})).status_code == 401
            assert (await client.post('/session/open', content=b'x'*4097)).status_code == 413
            assert (await client.post('/session/open', json={'challenge':'!', 'signature':'!'})).status_code == 400
            challenge = (await client.post('/session/challenge')).json()['challenge']
            response = await client.post('/session/open', json=signed(server, key, challenge))
            assert response.status_code == 200
            token = response.json()['session']
            headers = {'Authorization':'Bearer '+token}
            assert (await client.post('/mcp', headers=headers)).json()['agent'] == config.agent
            other = server.sessions.open(signed(server,key))['session']
            assert (await client.post('/mcp', headers={'Authorization':'Bearer '+other,'mcp-session-id':'transport-one'})).status_code == 401
            assert (await client.post('/mcp', headers=dict(headers, **{'mcp-session-id':'transport-one'}))).status_code == 200
            hashed = hashlib.sha256(token.encode()).hexdigest()
            server.sessions.sessions[hashed] = time.monotonic()
            assert (await client.post('/mcp', headers=headers)).status_code == 401
        # Real capture routes must authenticate before an integrity refusal.
        server.store.integrity_findings = [dict(kind='damage')]
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.streamable_http_app()), base_url='http://test') as client:
            assert (await client.post('/ingest', headers={'Authorization':'Bearer '+other}, json={})).status_code == 401
            assert (await client.post('/ingest', headers={'Authorization':'Bearer bad'}, json={})).status_code == 401
    finally:
        server.store.close()


@pytest.mark.parametrize('mode', ['hard', 'unhealthy', 'audit_failure'])
def test_failure_mode_login(config, monkeypatch, mode):
    server, key = setup(config)
    try:
        body = signed(server,key)
        before = {p.name:p.read_bytes() for p in server.store.root.glob('*.jsonl')}
        if mode == 'hard':
            server.store.integrity_failed = True
        elif mode == 'unhealthy':
            server.store.unhealthy = True
        else:
            def broken(entry):
                raise OSError('audit failed')
            monkeypatch.setattr(server.store, 'audit', broken)
        if mode == 'audit_failure':
            with pytest.raises(LoginError) as caught:
                server.sessions.open(body)
            assert caught.value.status == 503 and not server.sessions.sessions
        else:
            assert server.sessions.open(body)['session']
            assert before == {p.name:p.read_bytes() for p in server.store.root.glob('*.jsonl')}
    finally:
        server.store.close()
