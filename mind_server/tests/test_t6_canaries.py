import hashlib
import json
from pathlib import Path
import pytest
from mind_server.store import Store
from mind_server.canaries import SEARCHABLE, registry
from mind_server.state import read_state


def test_creation_and_hidden(config):
    config.layers.L3 = True
    store = Store(config)
    anchors = registry(store)
    for name in SEARCHABLE:
        lines = (store.root / (name + '.jsonl')).read_bytes().splitlines(keepends=True)
        assert len(lines) == 2
        row = json.loads(lines[1])
        assert row['kind'] == 'canary' and len(row['value']) == 32
        assert anchors[name] == hashlib.sha256(lines[1]).hexdigest()
    assert read_state(store) == ({}, [])
    assert not store.failed_ledgers


@pytest.mark.parametrize('extra', [False, True])
def test_registry_crash(config, extra):
    config.layers.L3 = True
    store = Store(config)
    path = Path(config.paths.install) / 'canaries.json'
    data = registry(store)
    del data['observations']
    path.write_text(json.dumps(data))
    if extra:
        store.append('observations', dict(kind='observation'), 'obs_')
    config.layers.L3 = True
    store.close()
    store = Store(config)
    read_state(store)
    assert ('observations' in store.failed_ledgers) == extra
    assert ('observations' in registry(store)) != extra


def test_missing_registered(config):
    config.layers.L3 = True
    store = Store(config)
    path = store.root / 'observations.jsonl'
    path.unlink()
    config.layers.L3 = True
    store.close()
    store = Store(config)
    read_state(store)
    assert not path.exists() and 'observations' in store.failed_ledgers
    from mind_server.store import Refused
    with pytest.raises(Refused, match='Repair'):
        store.append('observations', dict(kind='observation'), 'obs_')
    assert not path.exists()


def test_unreadable_registry(config, monkeypatch):
    config.layers.L3 = True
    store = Store(config)
    (Path(config.paths.install) / 'canaries.json').write_text('{broken')
    config.layers.L3 = True
    store.close()
    store = Store(config)
    read_state(store)
    assert set(SEARCHABLE) <= set(store.failed_ledgers)
    real = Path.read_text
    def unreadable(path, *args, **kwargs):
        if path.name == 'canaries.json':
            raise PermissionError('registry denied')
        return real(path, *args, **kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(Path, 'read_text', unreadable)
        store.close()
        store = Store(config)
        read_state(store)
        assert set(SEARCHABLE) <= set(store.failed_ledgers)
        from mind_server.canaries import registered
        assert registered(store, 'observations')
    (Path(config.paths.install) / 'canaries.json').unlink()
    read_state(store)
    assert set(SEARCHABLE) <= set(store.failed_ledgers)


def test_version_three(config):
    config.layers.L3 = True
    store = Store(config)
    path = store.root / 'observations.jsonl'
    path.write_bytes(path.read_bytes().replace(b'"schema_version":8', b'"schema_version":3'))
    store.close()
    with pytest.raises(ValueError, match='schema_version'):
        Store(config)
