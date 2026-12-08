import json
from pathlib import Path
import pytest
from mind_server.server import MindServer
from mind_server.foundation import view
from mind_server.integrity import digest
from mind_server.cli import main


def test_first_pin_and_resource(config):
    server = MindServer(config)
    pin = json.loads((Path(config.paths.install) / 'foundation.json').read_bytes())
    assert pin['sha256'] == digest(Path(config.foundation.path).read_bytes())
    assert (Path(config.paths.install) / 'installed.json').exists()
    result = server.foundation()
    assert result['text'] == 'Fixture foundation.\n'
    assert result['sha256'] == pin['sha256'] and result['pinned'] == pin
    assert result['matches'] and result['error'] is None
    from mind_server.wake_budget import read_budget
    assert read_budget(server.store)['bytes_spent'] == result['bytes']
    server.store.close()


def test_missing_first_foundation(config):
    Path(config.foundation.path).unlink()
    with pytest.raises(OSError):
        MindServer(config)
    assert not (Path(config.paths.install) / 'foundation.json').exists()
    assert not (Path(config.paths.install) / 'installed.json').exists()


@pytest.mark.parametrize('damage', ['missing', 'unreadable', 'changed', 'utf8', 'path', 'pin_missing', 'pin_bad'])
def test_foundation_findings(config, damage, monkeypatch):
    server = MindServer(config)
    pin_path = Path(config.paths.install) / 'foundation.json'
    original = pin_path.read_bytes()
    source = Path(config.foundation.path)
    server.store.close()
    if damage == 'missing':
        source.unlink()
    elif damage == 'unreadable':
        real = Path.read_bytes
        def denied(path):
            if path == source:
                raise PermissionError('denied')
            return real(path)
        monkeypatch.setattr(Path, 'read_bytes', denied)
    elif damage == 'changed':
        source.write_bytes(b'changed')
    elif damage == 'utf8':
        source.write_bytes(b'\xff')
    elif damage == 'path':
        source = source.with_name('other.txt')
        source.write_bytes(b'Fixture foundation.\n')
        config.foundation.path = str(source)
    elif damage == 'pin_missing':
        pin_path.unlink()
    else:
        pin_path.write_bytes(b'{bad')
    server = MindServer(config)
    result = view(server.store)
    assert not result['matches'] and result['error']
    assert any(f['kind'] == 'foundation' for f in server.whoami()['findings'])
    if damage not in ('pin_missing', 'pin_bad'):
        assert pin_path.read_bytes() == original
    elif damage == 'pin_missing':
        assert not pin_path.exists()
    else:
        assert pin_path.read_bytes() == b'{bad'
    if damage in ('missing', 'unreadable', 'utf8'):
        assert result['text'] is None
    server.store.close()


def test_pin_operator_lock(config, config_path, monkeypatch):
    server = MindServer(config)
    monkeypatch.setattr('sys.argv', ['mind-server', '--config', str(config_path), 'pin-foundation'])
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
    server.store.close()
    Path(config.foundation.path).write_bytes(b'new foundation')
    main()
    assert json.loads((Path(config.paths.install) / 'foundation.json').read_bytes())['sha256'] == digest(b'new foundation')
