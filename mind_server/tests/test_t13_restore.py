from pathlib import Path
import json
import pytest
from mind_server.server import MindServer
from mind_server.config import load_config
from test_t13_backup import fixture
from test_t13_operators import run


def test_restore_equivalent(config, config_path, tmp_path, monkeypatch, capsys):
    server = MindServer(config)
    identifier = server.observe(raw='restored evidence')['id']
    original = server.inspect(identifier)
    recalled = server.recall('restored evidence')
    server.seal([], 'words', 'no debts')
    server.store.close()
    _, result = run(config_path, monkeypatch, capsys, 'backup', str(tmp_path / 'copies'))
    folder = Path(result['folder'])
    target = tmp_path / 'restored'
    _, restored = run(config_path, monkeypatch, capsys, 'restore', str(folder), str(target))
    assert restored['check']['passed'] and len(restored['rewrites']) == 6
    assert json.loads((target / 'install/server-id.json').read_bytes()) != json.loads((folder / 'install/server-id.json').read_bytes())
    changed = load_config(target / 'config.json')
    assert Path(changed.foundation.path).is_relative_to(target)
    pin = json.loads((target / 'install/foundation.json').read_bytes())
    old_pin = json.loads((folder / 'install/foundation.json').read_bytes())
    assert pin['sha256'] == old_pin['sha256'] and pin['path'] == changed.foundation.path
    for p in (folder / 'ledgers' / config.agent).glob('*.jsonl'):
        assert p.read_bytes() == (target / 'ledgers' / config.agent / p.name).read_bytes()
    code, check = run(target / 'config.json', monkeypatch, capsys, 'check')
    assert code == 0 and check['passed']
    server = MindServer(changed)
    try:
        answer = server.inspect(identifier)
        assert answer['record'] == original['record']
        answer = server.recall('restored evidence')
        assert answer['records'] == recalled['records']
    finally:
        server.store.close()
    assert (target / 'state/backup.json').read_bytes() == (folder / 'backup.json').read_bytes()


@pytest.mark.parametrize('kind', ['nonempty', 'overlap', 'damaged', 'accepted', 'accepted-clean'])
def test_restore_refusals(config, config_path, tmp_path, monkeypatch, capsys, kind):
    fixture(config)
    if kind == 'accepted':
        Path(config.foundation.path).write_text('changed foundation')
    _, result = run(config_path, monkeypatch, capsys, 'backup', str(tmp_path / 'copies'), '--accept-findings')
    folder = Path(result['folder'])
    target = tmp_path / 'restored'
    if kind == 'nonempty':
        target.mkdir(); (target / 'keep').write_text('keep')
    elif kind == 'overlap':
        target = folder / 'inside'
    elif kind == 'damaged':
        (folder / 'foundation/foundation.txt').write_text('corrupted')
    with pytest.raises(SystemExit):
        run(config_path, monkeypatch, capsys, 'restore', str(folder), str(target))
    if kind in ('accepted', 'accepted-clean'):
        _, restored = run(config_path, monkeypatch, capsys, 'restore', str(folder), str(target), '--accept-findings')
        if kind == 'accepted-clean':
            assert restored['check']['passed']
            return
        assert restored['backup_check']['findings'] and restored['check']['findings']
        assert json.loads((target / 'state/backup.json').read_bytes())['check']['findings']

def test_restore_locked(config, config_path, tmp_path, monkeypatch, capsys):
    server = MindServer(config)
    try:
        with pytest.raises(SystemExit):
            run(config_path, monkeypatch, capsys, 'restore', str(tmp_path / 'unused'), str(tmp_path / 'target'))
    finally:
        server.store.close()
