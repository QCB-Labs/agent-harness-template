import os
from pathlib import Path
import pytest
from mind_server.server import MindServer
from mind_server.store import Refused
from test_t4 import capture, proposal
from test_t8_wake import records


@pytest.mark.parametrize('destination', ['observations', 'audit'])
@pytest.mark.asyncio
async def test_writer_failure_latches_and_restart_syncs(config, monkeypatch, destination):
    config.layers.L2 = True
    server = MindServer(config)
    original = os.fsync
    injected = []
    def failing(fd):
        if not injected:
            injected.append(fd)
            raise OSError('injected fsync failure')
        return original(fd)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(os, 'fsync', failing)
            with pytest.raises(OSError):
                if destination == 'observations':
                    capture(server)
                else:
                    server.store.audit(dict(call='injected'))
        latch = Path(config.paths.state)/'unhealthy.json'
        assert latch.exists()
        assert (await server.call_tool('whoami', {}))['writer_healthy'] is False
        for operation in [lambda:capture(server), lambda:server.propose(**proposal('percept', []))]:
            with pytest.raises(Refused) as caught:
                operation()
            assert caught.value.check == 'writer_unhealthy'
        server.store.close()
        calls = []
        def tracked(fd):
            calls.append(fd)
            return original(fd)
        with monkeypatch.context() as patch:
            patch.setattr(os, 'fsync', tracked)
            server = MindServer(config)
        assert len(calls) >= len(list(server.store.root.glob('*.jsonl')))
        assert not latch.exists()
        capture(server)
        assert len([r for r in records(server,'observations') if r.get('event')]) == 1
    finally:
        server.store.close()
