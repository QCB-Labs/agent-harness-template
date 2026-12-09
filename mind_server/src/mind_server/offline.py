"""Offline operator reads. Never starts a Store or repairs evidence."""
import json
import shutil
from pathlib import Path
from types import SimpleNamespace
from .integrity import check_bytes, required_findings
from .foundation import view
from .canaries import registry, verify
from .state import ledger_rows


def scan(config):
    store = SimpleNamespace(config=config, root=Path(config.paths.ledgers) / config.agent)
    findings, manifests = check_bytes(store)
    store.manifests = manifests
    findings.extend(required_findings(store))
    records = []
    try:
        anchors = registry(store)
    except (OSError, ValueError):
        anchors = {}
        findings.append(dict(kind='canaries', reason='Registry missing or invalid'))
    names = set(anchors) | {p.stem for p in store.root.glob('*.jsonl')}
    for name in sorted(names):
        path = store.root / (name + '.jsonl')
        try:
            raw = path.read_bytes()
            header = json.loads(raw.splitlines()[0])
            if (header.get('kind') != 'ledger_header' or header.get('schema_version') != 8
                    or header.get('ledger') != name):
                raise ValueError('Invalid header')
            records.extend(ledger_rows(path, raw))
            if name in anchors:
                verify(store, path, raw)
        except (OSError, ValueError, KeyError, IndexError, AttributeError) as error:
            findings.append(dict(kind='ledger_invalid', ledger=name, reason=str(error)))
    foundation = view(store)
    if foundation['error']:
        findings.append(dict(kind='foundation', reason=foundation['error']))
    sealed = {m['wake'] for m in manifests}
    wakes = {r['author']['wake'] for r in records if isinstance(r.get('author'), dict)
             and type(r['author'].get('wake')) is int} - sealed
    opened = sorted(w for w in wakes if w == config.session.wake)
    unsealed = sorted(w for w in wakes if w != config.session.wake)
    findings.extend(dict(kind='missing_seal', wake=w) for w in unsealed)
    return dict(passed=not findings, findings=findings, open=opened, unsealed=unsealed,
                latest_manifest=manifests[-1]['id'] if manifests else None), manifests


def gaps(config, since=None):
    from datetime import datetime
    cutoff = datetime.fromisoformat(since.replace('Z', '+00:00')) if since else None
    if cutoff is not None and cutoff.utcoffset() is None:
        raise ValueError('--since requires a UTC timestamp')
    result = []
    for manifest in reversed(scan(config)[1]):
        if cutoff and datetime.fromisoformat(manifest['at'].replace('Z', '+00:00')) < cutoff:
            continue
        drained = manifest.get('drained', {})
        row = dict(wake=manifest['wake'], at=manifest['at'])
        for key in ('capture', 'gaps', 'unconfirmed', 'missing_result', 'late_arrivals'):
            row[key] = drained.get(key, 'unavailable')
        row['drained'] = drained
        result.append(row)
    return result


def size(path):
    return sum(p.stat().st_size for p in Path(path).rglob('*') if p.is_file())


def status(config):
    from .wake_budget import read_budget
    from .store import Refused
    check, manifests = scan(config)
    root = Path(config.paths.ledgers) / config.agent
    free = shutil.disk_usage(root).free
    try:
        budget = read_budget(SimpleNamespace(config=config))
    except Refused as error:
        budget = dict(refused=True, failed_check=error.check, reason=error.reason)
    latest = manifests[-1] if manifests else {}
    return dict(writer_healthy=not (Path(config.paths.state) / 'unhealthy.json').exists(), layers=config.layers.model_dump(), budget=budget, ledger_bytes=size(root),
                blob_bytes=size(root / 'blobs'), free_bytes=free,
                latest_manifest=dict(wake=latest.get('wake'), at=latest.get('at')),
                unsealed_wakes=len(check['unsealed']) + len(check['open']),
                warning=free < config.limits.disk_warn_bytes)
