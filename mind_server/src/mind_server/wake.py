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


def details(store, cache=None):
    from .integrity import RefreshCache
    cache = RefreshCache() if cache is None else cache
    findings, manifests = check_bytes(store, cache=cache)
    integrity = any(f.get('status') != 'accepted' for f in findings)
    foundation = view(store)
    if foundation['error']:
        findings.append(dict(kind='foundation', reason=foundation['error'],
                             sha256=foundation['sha256'], path=store.config.foundation.path))
    records = []
    for path in sorted(store.root.glob('*.jsonl')):
        if path.stem != 'audit':
            scan = cache.ledger(store, path.stem)
            if scan.read_error is not None or scan.parse_error is not None:
                error = scan.read_error or scan.parse_error
                findings.append(dict(kind='parse_failure', reason=str(error)))
                return findings, manifests, [], [], True
            records.extend(scan.rows)
    seals = [r['content']['seal'] for r in records
             if r.get('kind') == 'observation' and 'seal' in r.get('content', {})]
    named = {seal['manifest'] for seal in seals}
    manifested = {m['wake'] for m in manifests}
    wakes = {r['author']['wake'] for r in records if isinstance(r.get('author'), dict)
             and type(r['author'].get('wake')) is int and r['author']['wake'] < store.config.session.wake}
    from .capture_http import mapping
    try:
        registered = mapping(store)
        wakes.update(r['wake'] for r in registered.values() if r['wake'] < store.config.session.wake)
    except (OSError, ValueError):
        findings.append(dict(kind='wake_registry_invalid'))
        return findings, manifests, [], [], True
    from .sealing import closing_plans, manual_plan
    plans, _ = closing_plans(store)
    pending = {wake for wake, plan in plans.items() if manual_plan(plan, registered)}
    findings.extend(dict(kind='manual_seal_pending', wake=wake) for wake in sorted(pending))
    dangling = [m for m in manifests if m['id'] not in named and m['wake'] not in pending]
    unsealed = sorted(w for w in wakes if w not in manifested)
    missing = sorted(set(unsealed) | {m['wake'] for m in dangling if m['wake'] < store.config.session.wake})
    current = store.config.session.wake
    missing = sorted(set(missing) | {seal['wake'] for seal in seals if seal.get('recovered')
                                   and (seal['wake'] in (current - 1, current)
                                        or seal.get('recovered_in') == current)})
    findings.extend(dict(kind='missing_seal', wake=w) for w in missing)
    findings.extend(dict(kind='manifest_without_seal', wake=m['wake'], manifest=m['id'])
                    for m in dangling if m['wake'] >= store.config.session.wake)
    if integrity and (unsealed or dangling):
        findings.append(dict(kind='recovery_blocked', reason='Integrity findings require exact operator acceptance.'))
    return findings, manifests, dangling, [wake for wake in unsealed if wake not in pending], integrity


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


def authorized(store, findings=None, cache=None):
    if not getattr(store, 'accepted', None):
        return False
    data = store.acceptance_record
    try:
        for name, entry in data['ledgers'].items():
            if cache is not None:
                scan = cache.ledger(store, name)
                if scan.read_error is not None:
                    raise scan.read_error
                raw = scan.raw
            else:
                raw = (store.root / (name + '.jsonl')).read_bytes()
            if len(raw) < entry['offset'] or digest(raw[:entry['offset']]) != entry['sha256']:
                raise ValueError('Accepted prefix changed')
        if auxiliary(store) != store.acceptance_auxiliary:
            raise ValueError('Accepted auxiliary bytes changed')
        current = check_bytes(store, cache=cache)[0] if findings is None else findings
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


def registration_findings(store, manifests):
    from .capture_http import mapping
    try:
        registered = mapping(store)
    except (OSError, ValueError):
        return [dict(kind='wake_registry_invalid')]
    sealed = {manifest['wake'] for manifest in manifests}
    active = sorted(row['wake'] for row in registered.values() if row['wake'] not in sealed)
    return [dict(kind='wake_registration_overlap', wakes=active)] if len(active) > 1 else []


def refresh(store, cache=None):
    from .integrity import RefreshCache, required_findings
    from .sealing import closing_plans
    cache = RefreshCache() if cache is None else cache
    findings, manifests = check_bytes(store, cache=cache)
    store.manifests = manifests
    _, invalid_closings = closing_plans(store)
    invalid_metadata = invalid_closings + registration_findings(store, manifests)
    if invalid_metadata:
        findings.extend(invalid_metadata)
        store.integrity_failed = True
    required = required_findings(store, cache=cache)
    findings.extend(required)
    if required:
        store.integrity_failed = True
    for path in sorted(store.root.glob('*.jsonl')):
        scan = cache.ledger(store, path.stem)
        if scan.read_error is not None or scan.parse_error is not None:
            findings.append(dict(kind='parse_failure', reason='Ledger parsing failed'))
            store.integrity_failed = True
            break
    from .canaries import verify_canaries
    if store.config.layers.L3:
        try:
            anchors = cache.canaries_registry(store)
            for name in anchors:
                if name not in ('audit', 'manifests'):
                    try:
                        scan = cache.ledger(store, name)
                        if scan.read_error is not None:
                            raise scan.read_error
                        verify_canaries(anchors[name], scan.canaries, name)
                    except (OSError, ValueError, KeyError):
                        findings.append(dict(kind='canary_failed', ledger=name))
        except (OSError, ValueError):
            findings.append(dict(kind='canaries'))
    foundation = view(store)
    if foundation['error']:
        findings.append(dict(kind='foundation', reason=foundation['error'],
                             sha256=foundation['sha256'], path=store.config.foundation.path))
    if getattr(store, 'accepted', None) and not authorized(store, findings, cache=cache):
        store.accepted = None
    store.integrity_findings = findings
    if not store.integrity_failed and not findings and hasattr(store, 'record_file_stats'):
        store.record_file_stats()
        file_cache = getattr(store, '_file_cache', None)
        if file_cache is not None:
            from .store import stat_key
            file_cache['manifests'] = (stat_key(store.root / 'manifests.jsonl'), list(manifests))
    return findings


def soft(store):
    return bool(store.integrity_findings) and not authorized(store)


def emergency_request():
    return dict(learned='Recovered after an unsealed wake.', not_owed='Unknown after interruption.',
                checked=None, keep=[], emergency=True)


def recover_unsealed(store, wake, conversation, *, observation_author=None, before_manifest=None):
    """Durably plan and finish the same emergency seal used by the wake check."""
    from .integrity import atomic
    from .sealing import recover_wake
    with store.lock:
        store.guard()
        request = emergency_request()
        path = Path(store.config.paths.state) / f'closing-{wake}.json'
        author = dict(store.config.session.model_dump(), wake=wake, session=conversation)
        closing = {key: value for key, value in request.items() if key != 'keep'}
        plan = dict(request=request, closing=closing, prepared=[], author=author,
                    manual=before_manifest is not None)
        if path.exists():
            saved = json.loads(path.read_bytes())
            if saved != plan and saved != {key: value for key, value in plan.items() if key != "manual"}:
                from .store import Refused
                raise Refused('seal_in_progress', 'A different closing already exists.')
        else:
            atomic(path, plan)
            if hasattr(store, 'record_file_stats'):
                store.record_file_stats()
        return recover_wake(store, wake, conversation, plan=plan, observation_author=observation_author,
                            before_manifest=before_manifest)


def check(store):
    with store.lock:
        from .integrity import RefreshCache
        cache = RefreshCache()
        refresh(store, cache=cache)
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
        from .sealing import seal_observation, internal_observation
        findings, manifests, dangling, unsealed, integrity = details(store, cache=cache)
        accepted = store.accepted if authorized(store, findings, cache=cache) else None
        landed = []
        if not soft(store):
            if accepted:
                from .state import recover
                recover(store)
            for manifest in dangling:
                observation = seal_observation(store, manifest, manifest.get('drained', {'capture':'unavailable'}), recovered=True)
                landed.append(observation['id'])
            for wake in unsealed:
                from .capture_http import mapping
                author = store.config.session.model_dump()
                conversation = next((key for key, row in mapping(store).items() if row['wake'] == wake),
                                    author['session'])
                result = recover_unsealed(store, wake, conversation, observation_author=author)
                landed.extend((result['manifest'], result['seal']))
        if accepted:
            findings = [dict(f, status='accepted', accepted=accepted) for f in findings]
        result = dict(wake=store.config.session.wake, findings=findings, passed=not findings)
        if not soft(store):
            landed.append(internal_observation(store, 'wake_check',
                          '\n'.join(json.dumps(f, sort_keys=True) for f in findings) or 'Wake check passed.', dict(check=result))['id'])
        store.wake_check, store.check_landed = result, landed
        return result
