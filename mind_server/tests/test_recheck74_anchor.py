import json
from pathlib import Path
import pytest
from mind_server.server import MindServer
from mind_server.integrity import check_bytes
from mind_server.store import Refused

@pytest.mark.parametrize('anchor', [True, False])
def test_empty_manifest_after_seal(config, anchor):
    s = MindServer(config)
    try:
        s.seal([], 'done', 'no debts')
        p = s.store.root/'manifests.jsonl'
        p.write_bytes(p.read_bytes().splitlines(keepends=True)[0])
        if not anchor:
            (Path(config.paths.state)/'manifest-anchor.json').unlink()
        kinds = {f['kind'] for f in check_bytes(s.store)[0]}
        assert 'manifest_missing' in kinds
        if anchor:
            assert 'manifest_anchor' in kinds
        with pytest.raises(Refused):
            s.seal([], 'again', 'no debts')
    finally:
        s.store.close()

def test_never_sealed_and_orphan_anchor(config):
    s = MindServer(config)
    try:
        assert not check_bytes(s.store)[0]
        Path(config.paths.state).mkdir(parents=True, exist_ok=True)
        (Path(config.paths.state)/'manifest-anchor.json').write_text('broken')
        assert any(f['kind'] == 'manifest_anchor' for f in check_bytes(s.store)[0])
    finally:
        s.store.close()

