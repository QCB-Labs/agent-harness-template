"""Private, durable anchors for complete searchable-ledger scans."""
import hashlib
import json
import os
from pathlib import Path
import secrets
import tempfile
from .server_io import append_json, utc_now

SEARCHABLE = ('observations', 'percepts', 'episodes', 'beliefs', 'rulings',
              'threads', 'commitments', 'refusals')


def validate_registry(data):
    if not isinstance(data, dict) or any(not isinstance(k, str) or not isinstance(v, str)
                                         or len(v) != 64 for k, v in data.items()):
        raise ValueError('Invalid canary registry')
    return data


def registry(store):
    path = Path(store.config.paths.install) / 'canaries.json'
    return validate_registry(json.loads(path.read_text(encoding='utf-8')))


def registered(store, name):
    if name not in SEARCHABLE:
        return False
    try:
        return name in registry(store)
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        return True


def save(store, data):
    path = Path(store.config.paths.install) / 'canaries.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, mode='w', encoding='utf-8', delete=False) as stream:
            temp = Path(stream.name)
            json.dump(data, stream, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if temp is not None and temp.exists():
            temp.unlink()


def initialize(store):
    try:
        data = registry(store)
    except FileNotFoundError:
        data = {}
    except (OSError, ValueError):
        return
    for name in SEARCHABLE:
        path = store.root / (name + '.jsonl')
        if name in data:
            continue
        if not path.exists():
            store.ledger(name)
            append_json(path, dict(kind='canary', ledger=name, value=secrets.token_hex(16), at=utc_now()))
        lines = path.read_bytes().splitlines(keepends=True)
        if len(lines) == 2:
            row = json.loads(lines[1])
            if row.get('kind') == 'canary' and row.get('ledger') == name:
                data[name] = hashlib.sha256(lines[1]).hexdigest()
                save(store, data)


def verify_canaries(expected, canaries, name):
    if len(canaries) != 1 or hashlib.sha256(canaries[0]).hexdigest() != expected:
        raise ValueError('Canary missing or changed: ' + name)


def verify(store, path, data=None):
    expected = registry(store)[path.stem]
    lines = (path.read_bytes() if data is None else data).splitlines(keepends=True)
    found = []
    for line in lines:
        try:
            if json.loads(line).get('kind') == 'canary':
                found.append(line)
        except (ValueError, AttributeError):
            pass
    verify_canaries(expected, found, path.stem)
