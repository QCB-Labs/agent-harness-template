import json
from pathlib import Path
import pytest
from mind_server.server import MindServer
from test_t13_operators import run, snapshot


def fixture(config):
    server = MindServer(config)
    server.observe(raw='backup evidence')
    server.observe(raw='x' * (config.limits.max_inline_bytes + 1))
    server.seal([], 'words', 'no debts')
    server.store.close()
    state = Path(config.paths.state)
    state.mkdir(parents=True, exist_ok=True)
    transcript = state.parent / 'client-transcript.txt'
    transcript.write_text('client only')
    (state / 'wakes.json').write_text(json.dumps({'fixture': {'path': str(transcript)}}))
    (state / 'cursors.json').write_text(json.dumps({'fixture': {'path': str(transcript), 'offset': 0}}))


def test_backup_layout_verify(config, config_path, tmp_path, monkeypatch, capsys):
    fixture(config)
    destination = tmp_path / 'copies'
    _, result = run(config_path, monkeypatch, capsys, 'backup', str(destination))
    folder = Path(result['folder'])
    assert result['check']['passed']
    assert any('/blobs/' in k for k in result['files'])
    assert 'state/wakes.json' in result['files']
    assert 'state/cursors.json' in result['files']
    assert not any('client-transcript' in k for k in result['files'])
    assert 'state/wakes.json' in result['external_references']
    assert 'foundation/foundation.txt' in result['files']
    assert 'config.json' in result['files']
    assert any(k.startswith('ledgers/') for k in result['files'])
    assert any(k.startswith('install/') for k in result['files'])
    assert all('.writer.lock' not in k for k in result['files'])
    assert result['external_references']['capture.transcripts'] == config.capture.transcripts
    code, verified = run(config_path, monkeypatch, capsys, 'verify-backup', str(folder))
    assert code == 0 and verified['passed']
    (folder / 'foundation/foundation.txt').write_text('changed')
    (folder / 'extra.txt').write_text('extra')
    (folder / 'config.json').unlink()
    code, verified = run(config_path, monkeypatch, capsys, 'verify-backup', str(folder))
    assert code == 1
    assert verified['missing'] == ['config.json'] and verified['extra'] == ['extra.txt']
    assert verified['changed'] == ['foundation/foundation.txt']


@pytest.mark.parametrize('tree', ['ledgers', 'install', 'state'])
def test_backup_overlap(config, config_path, monkeypatch, capsys, tree):
    fixture(config)
    with pytest.raises(SystemExit):
        run(config_path, monkeypatch, capsys, 'backup', str(Path(getattr(config.paths, tree)) / 'copies'))


def test_backup_damage_and_interruption(config, config_path, tmp_path, monkeypatch, capsys):
    fixture(config)
    foundation = Path(config.foundation.path)
    foundation.write_text('changed foundation')
    destination = tmp_path / 'copies'
    with pytest.raises(SystemExit):
        run(config_path, monkeypatch, capsys, 'backup', str(destination))
    assert not destination.exists()
    _, result = run(config_path, monkeypatch, capsys, 'backup', str(destination), '--accept-findings')
    assert not result['check']['passed']
    from mind_server import backups
    monkeypatch.setattr(backups, 'copy_tree', lambda *a: (_ for _ in ()).throw(OSError('interrupted')))
    second = tmp_path / 'interrupted'
    with pytest.raises(SystemExit):
        run(config_path, monkeypatch, capsys, 'backup', str(second), '--accept-findings')
    assert not list(second.iterdir())


@pytest.mark.parametrize('command', ['backup', 'verify-backup'])
def test_backup_locked(config, config_path, tmp_path, monkeypatch, capsys, command):
    server = MindServer(config)
    try:
        with pytest.raises(SystemExit):
            run(config_path, monkeypatch, capsys, command, str(tmp_path / 'unused'))
    finally:
        server.store.close()
