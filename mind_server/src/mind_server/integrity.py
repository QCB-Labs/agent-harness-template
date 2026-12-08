"""Checks of immutable byte prefixes, before ledger parsing or recovery."""
import hashlib
import json
import os
import tempfile
from pathlib import Path
from .server_io import utc_now


def digest(data):
    return hashlib.sha256(data).hexdigest()


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, mode='w', encoding='utf-8', delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(data, stream, ensure_ascii=False, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def state_file(store, prefix, data):
    name = prefix + '-' + utc_now().replace(':', '-') + '.json'
    atomic(Path(store.config.paths.state) / name, data)
    return name


def check_bytes(store):
    findings, manifests, previous = [], [], None
    path = store.root / 'manifests.jsonl'
    if path.exists():
        for index, line in enumerate(path.read_bytes().splitlines(keepends=True)):
            if index == 0:
                continue
            try:
                row = json.loads(line)
                if row['kind'] != 'manifest' or row['previous'] != previous:
                    findings.append(dict(kind='manifest_chain', line=index))
                manifests.append(row)
            except (ValueError, KeyError, TypeError):
                findings.append(dict(kind='manifest_chain', line=index))
            previous = digest(line)
    if manifests:
        latest = manifests[-1]
        for name, expected in sorted(latest['ledgers'].items()):
            path = store.root / (name + '.jsonl')
            try:
                data = path.read_bytes()
                if len(data) < expected['offset']:
                    findings.append(dict(kind='ledger_short', ledger=name))
                elif digest(data[:expected['offset']]) != expected['sha256']:
                    findings.append(dict(kind='prefix_hash', ledger=name))
            except OSError:
                findings.append(dict(kind='ledger_missing', ledger=name))
        try:
            actual = json.loads((Path(store.config.paths.install) / 'canaries.json').read_bytes())
        except (OSError, ValueError):
            actual = None
        if actual != latest['canaries']:
            findings.append(dict(kind='canaries'))
    return findings, manifests
