from pathlib import Path
import pytest
from mind_server.server import MindServer
from mind_server.offline import scan
from mind_server.backups import backup, verify_backup


def test_missing_and_corrupt_blobs_checked_everywhere(config, config_path, tmp_path):
    server = MindServer(config)
    server.observe(raw='x' * (config.limits.max_inline_bytes + 1))
    server.observe(raw='y' * (config.limits.max_inline_bytes + 1))
    server.seal([], 'words', 'no debts')
    server.store.close()
    good = backup(config, config_path, tmp_path/'good')['folder']
    blobs = sorted((server.store.root/'blobs').iterdir())
    blobs[0].unlink()
    blobs[1].write_bytes(b'corrupted')
    findings = scan(config)[0]['findings']
    assert len([f for f in findings if f['kind'].startswith('blob_')]) == 2
    with pytest.raises(ValueError, match='integrity'):
        backup(config, config_path, tmp_path/'refused')
    bad = backup(config, config_path, tmp_path/'bad', True)['folder']
    assert verify_backup(good)['passed']
    assert not verify_backup(bad)['passed']
    server = MindServer(config)
    assert len([f for f in server.store.integrity_findings if f['kind'].startswith('blob_')]) == 2
    server.store.close()
