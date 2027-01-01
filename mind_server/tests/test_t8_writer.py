import json
from copy import deepcopy
from pathlib import Path
import subprocess
import sys
import pytest
from mind_server.store import Store
from mind_server.server import MindServer


def test_shared_ledger_lock(config):
    first = Store(config)
    other = deepcopy(config)
    other.paths.state += '-different'
    with pytest.raises(ValueError, match=r'\.writer\.lock'):
        Store(other)
    first.close()
    Store(other).close()


def test_dead_process_releases_lock(config_path, config):
    script = ('from mind_server.store import Store; from mind_server.config import load_config; '
              'import sys,time; s=Store(load_config(sys.argv[1])); print("ready",flush=True); time.sleep(60)')
    process = subprocess.Popen([sys.executable, '-c', script, str(config_path)],
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        assert process.stdout.readline().strip() == 'ready'
        with pytest.raises(ValueError, match=r'\.writer\.lock'):
            Store(config)
    finally:
        process.kill()
        process.wait(timeout=10)
        process.stdout.close()
        process.stderr.close()
    Store(config).close()


def test_previous_schema_refused(config):
    store = Store(config)
    path = store.root / 'observations.jsonl'
    store.close()
    path.write_bytes(path.read_bytes().replace(b'"schema_version":8', b'"schema_version":5'))
    with pytest.raises(ValueError, match='schema_version'):
        Store(config)


@pytest.mark.asyncio
async def test_parse_failure_preserves_evidence(config):
    store = Store(config)
    with (store.root / 'observations.jsonl').open('ab') as stream:
        stream.write(b'{bad\n{"kind":"observation"}\n')
    before = {p.name: p.read_bytes() for p in store.root.glob('*.jsonl')}
    store.close()
    server = MindServer(config)
    assert server.store.integrity_failed
    result = await server.call_tool('whoami', {})
    assert not result['passed'] and result['findings'][-1]['kind'] == 'parse_failure'
    assert (await server.call_tool('observe', {'raw': 'no'}))['failed_check'] == 'integrity_failed'
    assert before == {p.name: p.read_bytes() for p in server.store.root.glob('*.jsonl')}
    assert list(Path(config.paths.state).glob('integrity-*.json'))
    server.store.close()
