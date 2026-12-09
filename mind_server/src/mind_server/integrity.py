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
    exact_lines = []
    store.anchor_repair = None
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
                from .store import record_id
                if row['id'] != record_id(row, 'man_'):
                    findings.append(dict(kind='manifest_id', line=index))
                if not line.endswith(b'\n'):
                    findings.append(dict(kind='manifest_anchor', reason='Incomplete manifest line'))
                manifests.append(row)
                exact_lines.append(line)
            except (ValueError, KeyError, TypeError):
                findings.append(dict(kind='manifest_chain', line=index))
                store.bad_manifest = True
            previous = digest(line)
    if not manifests:
        anchor_path = Path(store.config.paths.state) / 'manifest-anchor.json'
        try:
            anchor_path.read_bytes()
        except FileNotFoundError:
            pass
        except OSError:
            findings.append(dict(kind='manifest_anchor', reason='Unreadable anchor names missing manifests'))
        else:
            findings.append(dict(kind='manifest_anchor', reason='The manifests named by the anchor are gone'))
        from .state import ledger_rows
        sealed = False
        for name in ('observations', 'audit'):
            try:
                for row in ledger_rows(store.root / (name + '.jsonl')):
                    content = row.get('content')
                    if (isinstance(content, dict) and content.get('seal')) or row.get('call') == 'checkpoint':
                        sealed = True
            except (OSError, ValueError):
                pass
        if sealed:
            findings.append(dict(kind='manifest_missing'))
    if manifests:
        latest = manifests[-1]
        expected_anchor = dict(id=latest['id'], sha256=digest(exact_lines[-1]), offset=len(manifest_bytes))
        anchor_path = Path(store.config.paths.state) / 'manifest-anchor.json'
        try:
            anchor = json.loads(anchor_path.read_bytes())
        except FileNotFoundError:
            anchor = None
        except (OSError, ValueError):
            anchor = {}
        if anchor != expected_anchor:
            repairable = not findings and (
                (anchor is None and len(manifests) == 1 and latest['previous'] is None) or
                (len(manifests) >= 2 and anchor == dict(
                    id=manifests[-2]['id'], sha256=digest(exact_lines[-2]),
                    offset=len(manifest_bytes) - len(exact_lines[-1]))
                 and latest['previous'] == digest(exact_lines[-2])))
            if repairable:
                store.anchor_repair = expected_anchor
            else:
                findings.append(dict(kind='manifest_anchor_missing' if anchor is None else 'manifest_anchor'))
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
    if store.anchor_repair is not None and not getattr(store, 'starting', False):
        findings.append(dict(kind='manifest_anchor_pending'))
    # Seal references must point to a manifest of the same wake.
    from .state import ledger_rows
    try:
        for observation in ledger_rows(store.root / 'observations.jsonl'):
            content = observation.get('content')
            content = content if isinstance(content, dict) else {}
            ref = content.get('bytes_ref')
            if ref:
                sha = ref.get('sha256', '') if isinstance(ref, dict) else ''
                if not isinstance(sha, str) or not re.fullmatch(r'[0-9a-f]{64}', sha):
                    findings.append(dict(kind='blob_invalid', observation=observation.get('id')))
                else:
                    try:
                        raw = (store.root / 'blobs' / sha).read_bytes()
                        if digest(raw) != sha:
                            findings.append(dict(kind='blob_hash', blob=sha))
                    except OSError:
                        findings.append(dict(kind='blob_missing', blob=sha))
            seal = content.get('seal')
            if seal and (not isinstance(seal, dict) or not any(
                    m['id'] == seal.get('manifest') and m['wake'] == seal.get('wake') for m in manifests)):
                findings.append(dict(kind='seal_manifest', observation=observation.get('id')))
    except (OSError, ValueError):
        pass  # Parsing failures are classified separately by the caller.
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
