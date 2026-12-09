import json
from pathlib import Path
import pytest
from mind_server.server import MindServer
from mind_server.store import Refused
from test_t8_wake import accepted, damaged_unsealed, records, restart


@pytest.mark.parametrize('damage', ['content', 'rehash', 'truncate', 'missing_anchor'])
def test_manifest_anchor_detects_damage(config, damage):
    from mind_server.store import record_id
    server = MindServer(config)
    server.seal([], 'first', 'no debts')
    server = restart(server, config)
    server.whoami()
    server.seal([], 'second', 'no debts')
    server.store.close()
    path = server.store.root / 'manifests.jsonl'
    lines = path.read_bytes().splitlines(keepends=True)
    if damage == 'missing_anchor':
        (Path(config.paths.state) / 'manifest-anchor.json').unlink(missing_ok=True)
    elif damage == 'truncate':
        path.write_bytes(b''.join(lines[:-1]))
    else:
        row = json.loads(lines[-1])
        row['closing']['learned'] = 'tampered'
        if damage == 'rehash':
            row['id'] = record_id(row, 'man_')
        lines[-1] = (json.dumps(row) + '\n').encode()
        path.write_bytes(b''.join(lines))
    from mind_server.offline import scan
    found = scan(config)[0]['findings']
    assert any(f['kind'] in ('manifest_id', 'manifest_anchor', 'manifest_anchor_missing') for f in found)


@pytest.mark.parametrize('previous', [False, True])
def test_manifest_anchor_crash_repair_once(config, previous):
    server = MindServer(config)
    server.seal([], 'first', 'no debts')
    anchor = Path(config.paths.state) / 'manifest-anchor.json'
    old = anchor.read_bytes() if anchor.exists() else b'{}'
    if previous:
        server = restart(server, config)
        server.whoami()
        server.seal([], 'second', 'no debts')
    server.store.close()
    if previous:
        anchor.write_bytes(old)
    else:
        anchor.unlink(missing_ok=True)
    server = MindServer(config)
    assert anchor.exists()
    repairs = [r for r in records(server, 'audit') if r.get('call') == 'repair_manifest_anchor']
    assert len(repairs) == 1
    server = restart(server, config, advance=False)
    assert len([r for r in records(server, 'audit') if r.get('call') == 'repair_manifest_anchor']) == 1
    server.store.close()


