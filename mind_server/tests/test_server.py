import asyncio
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mind_server.config import load_config
from mind_server.server import MindServer


@pytest.mark.parametrize('host', ['0.0.0.0', '192.168.0.1', 'localhost', '::'])
def test_nonloopback(config_path, host):
    data = json.loads(config_path.read_text())
    data['bind']['host'] = host
    config_path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match='127.0.0.1'):
        load_config(config_path)


def test_identity_clock_and_hidden_flags(config):
    server = MindServer(config)
    from datetime import datetime, timezone
    before = datetime.now(timezone.utc)
    result = server.whoami()
    assert set(result) == {'agent', 'session', 'wake', 'clock', 'findings', 'passed', 'auth_refusals_suppressed', 'writer_healthy', 'server_id', 'domains'}
    assert (result['agent'], result['session'], result['wake']) == (config.agent, config.session.session, config.session.wake)
    assert before <= datetime.fromisoformat(result['clock']) <= datetime.now(timezone.utc)
    assert json.loads(server.audit_path.read_text().splitlines()[-1])['startup'] == config.layers.model_dump()


def test_operator_status(config_path, config):
    result = subprocess.run([sys.executable, '-c', 'from mind_server.cli import main; main()', '--config', str(config_path), 'status'],
                            stdin=subprocess.DEVNULL, capture_output=True, text=True, check=True)
    assert json.loads(result.stdout)['layers'] == config.layers.model_dump()


@pytest.mark.asyncio
async def test_installed_wheel_http(tmp_path, config_path):
    package = Path(__file__).parents[1]
    wheel_dir = tmp_path / 'wheels'
    subprocess.run([sys.executable, '-m', 'pip', 'wheel', '--disable-pip-version-check', '--no-deps', '-w', str(wheel_dir), str(package)],
                   stdin=subprocess.DEVNULL, capture_output=True, check=True)
    env_dir = tmp_path / 'fresh'
    installed_env = dict(os.environ)
    installed_env.pop('PYTHONPATH', None)
    subprocess.run([sys.executable, '-m', 'pip', 'install', '--disable-pip-version-check',
                    '--ignore-installed', '--target', str(env_dir), str(next(wheel_dir.glob('*.whl')))],
                   stdin=subprocess.DEVNULL, capture_output=True, check=True, env=installed_env)
    isolated = [sys.executable, '-I', '-S', '-c']
    load_installed = f'import site; site.addsitedir({str(env_dir)!r}); '
    unrelated = tmp_path / 'unrelated'
    unrelated.mkdir()
    data = json.loads(config_path.read_text())
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        data['bind']['port'] = sock.getsockname()[1]
    config_path.write_text(json.dumps(data))
    import base64
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    from mind_server.auth import register_key
    private = Ed25519PrivateKey.generate()
    register_key(load_config(config_path), base64.b64encode(private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode())
    with (tmp_path / 'server.log').open('w') as log:
        process = subprocess.Popen([*isolated, load_installed + 'from mind_server.cli import main; main()',
                                    '--config', str(config_path)], cwd=unrelated,
                                   stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=installed_env)
        try:
            deadline = time.monotonic() + 30
            while True:
                try:
                    with socket.create_connection(('127.0.0.1', data['bind']['port']), timeout=.2):
                        break
                except OSError:
                    assert process.poll() is None, (tmp_path / 'server.log').read_text()
                    assert time.monotonic() < deadline
                    await asyncio.sleep(.1)
            import httpx
            base = f"http://127.0.0.1:{data['bind']['port']}"
            async with httpx.AsyncClient() as login:
                challenge = (await login.post(base+'/session/challenge')).json()
                message = f"mind-server.session.v1:{data['agent']}:{challenge['server_id']}:{challenge['challenge']}".encode()
                opened = await login.post(base+'/session/open', json=dict(challenge=challenge['challenge'], signature=base64.b64encode(private.sign(message)).decode()))
                assert opened.status_code == 200
                session = opened.json()['session']
            async with streamable_http_client(base+'/mcp', http_client=httpx.AsyncClient(headers={'Authorization':'Bearer '+session})) as (read, write, _):
                async with ClientSession(read, write) as client:
                    await client.initialize()
                    answer = await client.call_tool('whoami', {})
                    assert not answer.isError
                    identity = answer.structuredContent
                    assert identity['agent'] == data['agent']
                    assert set(identity) == {'agent', 'session', 'wake', 'clock', 'findings', 'passed', 'auth_refusals_suppressed', 'writer_healthy', 'server_id', 'domains'}
            installed = subprocess.run([*isolated, load_installed + 'import mind_server; print(mind_server.__path__[0])'],
                                       stdin=subprocess.DEVNULL, capture_output=True, text=True, check=True, env=installed_env)
            root = Path(installed.stdout.strip())
            assert root.is_relative_to(env_dir)
            assert not any(p.name in {'ledgers', 'install', 'state', 'config.json'} for p in root.rglob('*'))
            audit_text = (tmp_path / 'ledgers' / data['agent'] / 'audit.jsonl').read_text()
            import hashlib
            tool_audit = [r for r in map(json.loads, audit_text.splitlines()) if r.get('call') == 'whoami'][-1]
            assert tool_audit['agent'] == data['agent']
            assert tool_audit['session_hash'] == hashlib.sha256(session.encode()).hexdigest()
            assert session not in audit_text
            assert list(unrelated.iterdir()) == []
        finally:
            process.terminate()
            process.wait(timeout=15)
