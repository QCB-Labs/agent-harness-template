"""Checks of immutable byte prefixes, before ledger parsing or recovery."""
import hashlib
import json
import os
import re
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
    store.bad_manifest = False
    manifest_bytes = b''
    if path.exists():
        try:
            manifest_bytes = path.read_bytes()
        except OSError:
            findings.append(dict(kind='manifest_unreadable'))
            store.bad_manifest = True
        for index, line in enumerate(manifest_bytes.splitlines(keepends=True)):
            if index == 0:
                continue
            try:
                row = json.loads(line)
                if (row['kind'] != 'manifest' or not isinstance(row['ledgers'], dict)
                        or type(row['wake']) is not int or not isinstance(row['id'], str)
                        or not isinstance(row['canaries'], dict) or not isinstance(row['closing'], dict)
                        or not {'learned', 'not_owed', 'checked', 'kept', 'emergency'} <= row['closing'].keys()
                        or any(not re.fullmatch(r'[a-z_]+', name) or type(entry['offset']) is not int
                               or entry['offset'] < 0 or not isinstance(entry['sha256'], str)
                               for name, entry in row['ledgers'].items())):
                    raise ValueError('Invalid manifest shape')
                if row['previous'] != previous:
                    findings.append(dict(kind='manifest_chain', line=index))
                manifests.append(row)
            except (ValueError, KeyError, TypeError):
                findings.append(dict(kind='manifest_chain', line=index))
                store.bad_manifest = True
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
            registry_bytes = (Path(store.config.paths.install) / 'canaries.json').read_bytes()
            actual = json.loads(registry_bytes)
        except (OSError, ValueError):
            actual = None
            registry_bytes = None
        if actual != latest['canaries']:
            findings.append(dict(kind='canaries', sha256=digest(registry_bytes) if registry_bytes is not None else None))
        # An accepted checkpoint anchors the exact old manifest prefix. Historical
        # chain damage stays visible as accepted; further changes invalidate it.
        name = latest.get('accepted')
        if isinstance(name, str) and Path(name).name == name:
            try:
                accepted = json.loads((Path(store.config.paths.state) / name).read_bytes())
                anchor = accepted['ledgers']['manifests']
                if (len(manifest_bytes) >= anchor['offset'] and
                        digest(manifest_bytes[:anchor['offset']]) == anchor['sha256']):
                    findings = [dict(f, status='accepted', accepted=name)
                                if f['kind'] == 'manifest_chain' and f in accepted['findings'] else f
                                for f in findings]
            except (OSError, ValueError, KeyError, TypeError):
                pass
    return findings, manifests


def required_findings(store):
    """A required write destination cannot be rebuilt over lost evidence."""
    from .canaries import registry, verify
    install = Path(store.config.paths.install)
    installed = any((install / name).exists() for name in ('installed.json', 'foundation.json', 'canaries.json'))
    findings = []
    if getattr(store, 'bad_manifest', False):
        findings.append(dict(kind='required_ledger_invalid', ledger='manifests'))
    for name in ('observations', 'manifests', 'audit'):
        path = store.root / (name + '.jsonl')
        if installed and not path.exists():
            findings.append(dict(kind='required_ledger_missing', ledger=name))
        elif name == 'observations' and path.exists():
            bootstrap = False
            try:
                lines = path.read_bytes().splitlines(keepends=True)
                bootstrap = (not store.manifests and len(lines) == 2 and
                             json.loads(lines[1]).get('kind') == 'canary')
                anchors = registry(store)
                if name in anchors or not bootstrap:
                    verify(store, path)
            except FileNotFoundError:
                if not bootstrap:
                    findings.append(dict(kind='required_canary_failed', ledger=name))
            except (OSError, ValueError, KeyError, AttributeError):
                findings.append(dict(kind='required_canary_failed', ledger=name))
    return findings
