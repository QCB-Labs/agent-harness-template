import hashlib
from pathlib import Path
from mind_server.server import MindServer


def test_partial_final_blob_retry_is_atomic(config):
    server = MindServer(config)
    payload = 'x' * (config.limits.max_inline_bytes + 1)
    digest = hashlib.sha256(payload.encode()).hexdigest()
    final = server.store.root/'blobs'/digest
    final.parent.mkdir(parents=True, exist_ok=True)
    final.write_bytes(b'partial crash')
    try:
        assert server.observe(raw=payload)['id']
        assert final.read_bytes() == payload.encode()
        torn = list((Path(config.paths.state)/'torn-blobs').glob('*.bin'))
        assert len(torn) == 1 and torn[0].read_bytes() == b'partial crash'
        before = final.stat().st_mtime_ns
        assert server.observe(raw=payload)['id']
        assert final.stat().st_mtime_ns == before
        assert sorted(p.name for p in final.parent.iterdir()) == [digest]
    finally:
        server.store.close()
