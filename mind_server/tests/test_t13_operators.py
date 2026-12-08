import json
import sys
from pathlib import Path
import pytest
from mind_server.server import MindServer
from mind_server import cli


def run(config_path, monkeypatch, capsys, *args):
    monkeypatch.setattr(sys, 'argv', ['mind-server', '--config', str(config_path), *args])
    code = cli.main()
    return code, json.loads(capsys.readouterr().out)


def snapshot(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob('*') if p.is_file()}


def test_check_clean_tamper_purity(config, config_path, monkeypatch, capsys):
    server = MindServer(config)
    server.observe(raw='original bytes')
    server.seal([], 'words', 'no debts')
    server.store.close()
    root = config_path.parent
    lock = Path(config.paths.ledgers) / config.agent / '.writer.lock'
    lock.unlink()
    before = snapshot(root)
    code, result = run(config_path, monkeypatch, capsys, 'check')
    assert code == 0 and result['passed']
    after = snapshot(root)
    assert {k:v for k,v in after.items() if not k.endswith('.writer.lock')} == before
    assert set(after) - set(before) == {str(lock.relative_to(root))}
    ledger = lock.parent / 'observations.jsonl'
    ledger.write_bytes(ledger.read_bytes().replace(b'original bytes', b'changed! bytes'))
    code, result = run(config_path, monkeypatch, capsys, 'check')
    assert code == 1 and result['findings'][0]['kind'] == 'prefix_hash'


def test_unsealed_and_open(config, config_path, monkeypatch, capsys):
    server = MindServer(config)
    server.observe(raw='open')
    server.store.close()
    _, result = run(config_path, monkeypatch, capsys, 'check')
    assert result['open'] == [config.session.wake] and result['passed']
    data = json.loads(config_path.read_bytes())
    data['session']['wake'] += 1
    config_path.write_text(json.dumps(data))
    code, result = run(config_path, monkeypatch, capsys, 'check')
    assert code == 1 and result['findings'][-1]['kind'] == 'missing_seal'


def test_gaps_and_status(config, config_path, monkeypatch, capsys):
    from mind_server import offline
    server = MindServer(config)
    server.observe(raw='one')
    server.seal([], 'words', 'no debts')
    server.store.close()
    _, rows = run(config_path, monkeypatch, capsys, 'gaps')
    assert rows[0]['capture'] == 'unavailable'
    assert rows[0]['gaps'] == 'unavailable'
    monkeypatch.setattr(offline.shutil, 'disk_usage', lambda p: type('Disk', (), {'free': 1})())
    code, result = run(config_path, monkeypatch, capsys, 'status')
    assert code == 2 and result['warning'] and result['ledger_bytes'] > 0
    assert result['latest_manifest']['wake'] == config.session.wake


@pytest.mark.parametrize('command', ['check', 'gaps', 'status'])
def test_locked(config, config_path, monkeypatch, capsys, command):
    server = MindServer(config)
    try:
        with pytest.raises(SystemExit):
            run(config_path, monkeypatch, capsys, command)
    finally:
        server.store.close()

def test_gaps_figures_and_since(config, config_path, monkeypatch, capsys):
    from mind_server.sealing import checkpoint
    server = MindServer(config)
    drained = dict(capture='incomplete', gaps=[{'step': 3}], unconfirmed=2,
                   missing_result=1, late_arrivals=4)
    checkpoint(server.store, config.session.wake, dict(learned='words', not_owed='none',
               checked=None, kept=[], emergency=False), drained=drained)
    server.store.close()
    _, rows = run(config_path, monkeypatch, capsys, 'gaps')
    assert all(rows[0][k] == v for k, v in drained.items())
    _, rows = run(config_path, monkeypatch, capsys, 'gaps', '--since', '2099-01-01T00:00:00Z')
    assert rows == []
