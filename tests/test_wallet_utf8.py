"""UTF-8 wallet boundaries with invented subprocesses and no network."""
import json
import locale
import subprocess
import sys
import pytest
from tools import wallet

@pytest.mark.parametrize('garbled', [False, True])
def test_status_utf8_under_legacy_locale(monkeypatch, garbled):
    real = subprocess.run
    calls = []
    raw = b'\xff' if garbled else json.dumps({'data': {'mainnet': {'tokenStatus': 'VALID'}}, 'label': 'café'}, ensure_ascii=False).encode('utf-8')
    def fake(cmd, **kw):
        calls.append(cmd)
        return real([sys.executable, '-c', 'import sys; sys.stdout.buffer.write('+repr(raw)+'); sys.stderr.buffer.write("erreur café".encode("utf-8"))'], **kw)
    monkeypatch.setattr(locale, 'getencoding', lambda: 'cp1252')
    monkeypatch.setenv('PYTHONIOENCODING', 'cp1252')
    monkeypatch.setattr(wallet.subprocess, 'run', fake)
    assert wallet.wallet_session_ok() is (not garbled)
    assert len(calls) == 1

def test_transfer_unicode(monkeypatch):
    real = subprocess.run
    def fake(cmd, **kw):
        return real([sys.executable, '-c', 'import sys; sys.stdout.buffer.write("{\\\"label\\\":\\\"café\\\"}".encode("utf-8")); sys.stderr.buffer.write("échec".encode("utf-8"))'], **kw)
    monkeypatch.setattr(locale, 'getencoding', lambda: 'cp1252')
    monkeypatch.setattr(wallet.subprocess, 'run', fake)
    result = wallet.transfer_token('invented', 1, 'token', 'payer', 'key')
    assert json.loads(result.stdout)['label'] == 'café'
    assert result.stderr == 'échec'
