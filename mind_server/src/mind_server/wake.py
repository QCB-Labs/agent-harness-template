"""Ordered wake verification and repeatable recovery, never over unaccepted damage."""
import json
from pathlib import Path
from .integrity import check_bytes, digest, state_file
from .foundation import view
from .state import ledger_rows


def snapshot(store, strict=False):
    result = {}
    for path in sorted(store.root.glob('*.jsonl')):
        try:
            data = path.read_bytes()
            result[path.stem] = dict(offset=len(data), sha256=digest(data))
        except OSError:
            if strict:
                raise
            result[path.stem] = dict(error='unreadable')
    return result


def details(store):
    findings, manifests = check_bytes(store)
    integrity = any(f.get('status') != 'accepted' for f in findings)
    foundation = view(store)
    if foundation['error']:
        findings.append(dict(kind='foundation', reason=foundation['error'],
                             sha256=foundation['sha256'], path=store.config.foundation.path))
    records = []
    try:
        for path in sorted(store.root.glob('*.jsonl')):
            if path.stem != 'audit':
                records.extend(ledger_rows(path))
    except (ValueError, OSError) as error:
        findings.append(dict(kind='parse_failure', reason=str(error)))
        return findings, manifests, [], [], True
    named = {r['content']['seal']['manifest'] for r in records
             if r.get('kind') == 'observation' and 'seal' in r.get('content', {})}
    manifested = {m['wake'] for m in manifests}
    wakes = {r['author']['wake'] for r in records if isinstance(r.get('author'), dict)
             and type(r['author'].get('wake')) is int and r['author']['wake'] < store.config.session.wake}
    from .capture_http import mapping
    wakes.update(r['wake'] for r in mapping(store).values() if r['wake'] < store.config.session.wake)
    dangling = [m for m in manifests if m['id'] not in named]
    unsealed = sorted(w for w in wakes if w not in manifested)
    missing = sorted(set(unsealed) | {m['wake'] for m in dangling if m['wake'] < store.config.session.wake})
    findings.extend(dict(kind='missing_seal', wake=w) for w in missing)
    findings.extend(dict(kind='manifest_without_seal', wake=m['wake'], manifest=m['id'])
                    for m in dangling if m['wake'] >= store.config.session.wake)
    if integrity and (unsealed or dangling):
        findings.append(dict(kind='recovery_blocked', reason='Integrity findings require exact operator acceptance.'))
    return findings, manifests, dangling, unsealed, integrity


def auxiliary(store):
    def fingerprint(path):
        try:
            return digest(path.read_bytes())
        except FileNotFoundError:
            return None
    install = Path(store.config.paths.install)
    return dict(canaries=fingerprint(install / 'canaries.json'),
                foundation_pin=fingerprint(install / 'foundation.json'),
                foundation=fingerprint(Path(store.config.foundation.path)),
                manifest_anchor=fingerprint(Path(store.config.paths.state) / 'manifest-anchor.json'),
                blobs={p.name: fingerprint(p) for p in sorted((store.root / 'blobs').glob('*')) if p.is_file()})


def acceptance(store, findings, fingerprints):
    for path in sorted(Path(store.config.paths.state).glob('accepted-*.json'), reverse=True):
        try:
            data = json.loads(path.read_bytes())
            if (data['findings'] == findings and data['ledgers'] == fingerprints
                    and data['auxiliary'] == auxiliary(store)):
                store.acceptance_record = data
                store.acceptance_auxiliary = data['auxiliary']
                return path.name
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return None


def accept_findings(store):
    return state_file(store, 'accepted', dict(findings=details(store)[0],
                       ledgers=snapshot(store, strict=True), auxiliary=auxiliary(store)))


def authorized(store, findings=None):
    if not getattr(store, 'accepted', None):
        return False
    data = store.acceptance_record
    try:
        for name, entry in data['ledgers'].items():
            raw = (store.root / (name + '.jsonl')).read_bytes()
            if len(raw) < entry['offset'] or digest(raw[:entry['offset']]) != entry['sha256']:
                raise ValueError('Accepted prefix changed')
        if auxiliary(store) != store.acceptance_auxiliary:
            raise ValueError('Accepted auxiliary bytes changed')
        current = check_bytes(store)[0] if findings is None else findings
        allowed = data['findings']
        for finding in current:
            plain = {k: v for k, v in finding.items() if k not in ('status', 'accepted')}
            if plain not in allowed:
                raise ValueError('New finding')
    except (OSError, ValueError, KeyError):
        store.accepted = None
        return False
    return True


def own_auxiliary_write(store, key):
    if getattr(store, 'accepted', None):
        store.acceptance_auxiliary = dict(store.acceptance_auxiliary, **{key: auxiliary(store)[key]})


def refresh(store):
    from .integrity import required_findings
    findings, manifests = check_bytes(store)
    store.manifests = manifests
    required = required_findings(store)
    findings.extend(required)
    if required:
        store.integrity_failed = True
    try:
        for path in store.root.glob('*.jsonl'):
            list(ledger_rows(path))
    except (ValueError, OSError):
        findings.append(dict(kind='parse_failure', reason='Ledger parsing failed'))
        store.integrity_failed = True
    from .canaries import registry, verify
    if store.config.layers.L3:
        try:
            for name in registry(store):
                if name not in ('audit', 'manifests'):
                    try:
                        verify(store, store.root / (name + '.jsonl'))
                    except (OSError, ValueError, KeyError):
                        findings.append(dict(kind='canary_failed', ledger=name))
        except (OSError, ValueError):
            findings.append(dict(kind='canaries'))
    foundation = view(store)
    if foundation['error']:
        findings.append(dict(kind='foundation', reason=foundation['error'],
                             sha256=foundation['sha256'], path=store.config.foundation.path))
    if getattr(store, 'accepted', None) and not authorized(store, findings):
        store.accepted = None
    store.integrity_findings = findings
    return findings


def soft(store):
    return bool(store.integrity_findings) and not authorized(store)


def check(store):
    with store.lock:
        refresh(store)
        if store.integrity_failed:
            from .integrity import state_file
            result = dict(wake=store.config.session.wake, findings=store.integrity_findings, passed=False)
            state_file(store, 'integrity', result)
            return result
        if hasattr(store, 'wake_check'):
            result = dict(store.wake_check)
            if store.integrity_findings:
                result.update(findings=store.integrity_findings, passed=False)
            return result
        from .sealing import checkpoint, seal_observation, drain, internal_observation
        findings, manifests, dangling, unsealed, integrity = details(store)
        accepted = store.accepted if authorized(store, findings) else None
        landed = []
        if not soft(store):
            if accepted:
                from .state import recover
                recover(store)
            for manifest in dangling:
                observation = seal_observation(store, manifest, manifest.get('drained', {'capture':'unavailable'}), recovered=True)
                landed.append(observation['id'])
            for wake in unsealed:
                drained = drain(store, wake)
                closing = dict(learned='Recovered after an unsealed wake.', not_owed='Unknown after interruption.', checked=None, kept=[], emergency=True)
                manifest = checkpoint(store, wake, closing, accepted=accepted, drained=drained)
                landed.append(manifest['id'])
                landed.append(seal_observation(store, manifest, drained, recovered=True)['id'])
        if accepted:
            findings = [dict(f, status='accepted', accepted=accepted) for f in findings]
        result = dict(wake=store.config.session.wake, findings=findings, passed=not findings)
        if not soft(store):
            landed.append(internal_observation(store, 'wake_check',
                          '\n'.join(json.dumps(f, sort_keys=True) for f in findings) or 'Wake check passed.', dict(check=result))['id'])
        store.wake_check, store.check_landed = result, landed
        return result
