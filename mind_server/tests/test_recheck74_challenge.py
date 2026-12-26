import base64
import time
import pytest
from test_review73_auth import setup,signed
from mind_server.auth import LoginError, Sessions


def test_challenge_flood(config):
    s,key=setup(config)
    try:
        for _ in range(1000): assert s.sessions.challenge()['challenge']
        assert s.sessions.open(signed(s,key))['session']
        assert len(s.sessions.used)==1
    finally: s.store.close()

@pytest.mark.parametrize('part',[0,16,24,'foreign','expired','old'])
def test_challenge_authentication(config, monkeypatch, part):
    s,key=setup(config)
    try:
        challenge=s.sessions.challenge()['challenge']
        raw=bytearray(base64.b64decode(challenge))
        if isinstance(part,int):
            raw[part]^=1; challenge=base64.b64encode(raw).decode()
        elif part=='foreign': challenge=Sessions(s.store).challenge()['challenge']
        elif part=='expired':
            import mind_server.auth as auth
            now=time.monotonic(); monkeypatch.setattr(auth.time,'monotonic',lambda: now+61)
        elif part=='old': challenge=base64.b64encode(b'x'*32).decode()
        with pytest.raises(LoginError) as e: s.sessions.open(signed(s,key,challenge))
        assert e.value.status==(400 if part=='old' else 401)
        assert not s.sessions.used
    finally: s.store.close()

def test_used_success_only_and_audit_atomicity(config, monkeypatch):
    import mind_server.auth as auth
    s,key=setup(config)
    try:
        body=signed(s,key)
        with pytest.raises(LoginError): s.sessions.open(signed(s, __import__('cryptography.hazmat.primitives.asymmetric.ed25519',fromlist=['Ed25519PrivateKey']).Ed25519PrivateKey.generate(),body['challenge']))
        assert not s.sessions.used
        tokens=[s.sessions.open(signed(s,key))['session'] for _ in range(8)]
        before=dict(s.sessions.sessions); used=dict(s.sessions.used)
        def fail(row): raise OSError('audit')
        with monkeypatch.context() as m:
            m.setattr(s.store,'audit',fail)
            with pytest.raises(LoginError) as e: s.sessions.open(body)
            assert e.value.status==503
        assert s.sessions.sessions==before and s.sessions.used==used
        with pytest.raises(LoginError) as unavailable:
            s.sessions.open(body)
        assert unavailable.value.status == 503
        s.store.close()
        from mind_server.server import MindServer
        s = MindServer(config)
        with pytest.raises(LoginError):
            s.sessions.open(body)
        fresh = signed(s, key)
        assert s.sessions.open(fresh)['session']
        with pytest.raises(LoginError):
            s.sessions.open(fresh)
        now=time.monotonic(); monkeypatch.setattr(auth.time,'monotonic',lambda: now+61)
        s.sessions.purge(); assert not s.sessions.used
    finally: s.store.close()
