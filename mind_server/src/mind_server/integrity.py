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


class RefreshCache:
    """Single-pass per-refresh cache of scanned ledgers and canary registry."""
    def __init__(self):
        self.scans = {}
        self._canaries_loaded = False
        self._canaries_raw = None
        self._canaries_parsed = None
        self._canaries_error = None

    def ledger(self, store, name):
        scan = self.scans.get(name)
        if scan is None:
            from .state import scan_ledger
            scan = scan_ledger(store.root / (name + '.jsonl'))
            self.scans[name] = scan
        return scan

    def _load_canaries(self, store):
        if not self._canaries_loaded:
            self._canaries_loaded = True
            path = Path(store.config.paths.install) / 'canaries.json'
            try:
                self._canaries_raw = path.read_bytes()
                self._canaries_parsed = json.loads(self._canaries_raw)
            except (OSError, ValueError) as error:
                self._canaries_error = error

    def canaries_raw(self, store):
        self._load_canaries(store)
        if self._canaries_error is not None:
            return None, None
        return self._canaries_raw, self._canaries_parsed

    def canaries_registry(self, store):
        self._load_canaries(store)
        if self._canaries_error is not None:
            raise self._canaries_error
        from .canaries import validate_registry
        return validate_registry(self._canaries_parsed)


def check_bytes(store, cache=None):
    cache = RefreshCache() if cache is None else cache
    findings, manifests, previous = [], [], None
    store.bad_manifest = False
    manifest_bytes = b''
    exact_lines = []
    store.anchor_repair = None
    manifest_scan = cache.ledger(store, 'manifests')
    if manifest_scan.read_error is not None:
        if not isinstance(manifest_scan.read_error, FileNotFoundError):
            findings.append(dict(kind='manifest_unreadable'))
            store.bad_manifest = True
    else:
        manifest_bytes = manifest_scan.raw
        from .torn import _BAD
        from .store import record_id
        for index, (_, line, row) in enumerate(manifest_scan.lines):
            if index == 0:
                continue
            try:
                if row is _BAD or not isinstance(row, dict):
                    raise ValueError('Invalid manifest JSON')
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
        sealed = False
        for name in ('observations', 'audit'):
            scan = cache.ledger(store, name)
            if scan.read_error is None:
                for row in scan.rows:
                    content = row.get('content')
                    if (isinstance(content, dict) and content.get('seal')) or row.get('call') == 'checkpoint':
                        sealed = True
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
            scan = cache.ledger(store, name)
            if scan.read_error is not None:
                findings.append(dict(kind='ledger_missing', ledger=name))
            elif len(scan.raw) < expected['offset']:
                findings.append(dict(kind='ledger_short', ledger=name))
            elif digest(scan.raw[:expected['offset']]) != expected['sha256']:
                findings.append(dict(kind='prefix_hash', ledger=name))
        registry_bytes, actual = cache.canaries_raw(store)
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
    # Seal references must point to a manifest of the same wake; hash each blob at most once.
    obs_scan = cache.ledger(store, 'observations')
    if obs_scan.read_error is None:
        checked_blobs = {}
        manifest_keys = {(m['id'], m['wake']) for m in manifests}
        for observation in obs_scan.rows:
            content = observation.get('content')
            content = content if isinstance(content, dict) else {}
            ref = content.get('bytes_ref')
            if ref:
                sha = ref.get('sha256', '') if isinstance(ref, dict) else ''
                if not isinstance(sha, str) or not re.fullmatch(r'[0-9a-f]{64}', sha):
                    findings.append(dict(kind='blob_invalid', observation=observation.get('id')))
                elif sha not in checked_blobs:
                    try:
                        raw = (store.root / 'blobs' / sha).read_bytes()
                        if digest(raw) != sha:
                            checked_blobs[sha] = 'blob_hash'
                            findings.append(dict(kind='blob_hash', blob=sha))
                        else:
                            checked_blobs[sha] = 'ok'
                    except OSError:
                        checked_blobs[sha] = 'blob_missing'
                        findings.append(dict(kind='blob_missing', blob=sha))
            seal = content.get('seal')
            if seal and (not isinstance(seal, dict) or (seal.get('manifest'), seal.get('wake')) not in manifest_keys):
                findings.append(dict(kind='seal_manifest', observation=observation.get('id')))
    return findings, manifests


def required_findings(store, cache=None):
    """A required write destination cannot be rebuilt over lost evidence."""
    cache = RefreshCache() if cache is None else cache
    from .canaries import verify_canaries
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
                scan = cache.ledger(store, name)
                if scan.read_error is not None:
                    raise scan.read_error
                bootstrap = (not store.manifests and len(scan.lines) == 2 and
                             isinstance(scan.lines[1][2], dict) and
                             scan.lines[1][2].get('kind') == 'canary')
                anchors = cache.canaries_registry(store)
                if name in anchors or not bootstrap:
                    verify_canaries(anchors[name], scan.canaries, name)
            except FileNotFoundError:
                if not bootstrap:
                    findings.append(dict(kind='required_canary_failed', ledger=name))
            except (OSError, ValueError, KeyError, AttributeError):
                findings.append(dict(kind='required_canary_failed', ledger=name))
    return findings
