"""Closing words, consistent byte checkpoints, and trusted server observations."""
import json
from pathlib import Path
from .server_io import utc_now
from .store import Refused
from .integrity import digest


def drain(store, wake=None):
    from .sweep import drain as capture_drain
    return capture_drain(store, wake)


def internal_observation(store, channel, raw, content):
    return store.append('observations', dict(
        kind='observation', at=utc_now(), author=store.config.session.model_dump(),
        domain=['system'], derived_from=[],
        provenance=dict(type='direct_observation', channel=channel,
                        source={'kind': 'self' if channel == 'seal' else 'system'}),
        authority=dict(instruction=False, factual_evidence=channel != 'seal'), external_origin=channel == 'seal',
        lifecycle='active', carried_types=['direct_observation'],
        content=dict(raw=raw, **content), event=None, status='delivered', route='server'), 'obs_')


def manifests(store):
    from .state import ledger_rows
    path = store.root / 'manifests.jsonl'
    return list(ledger_rows(path)) if path.exists() else []


def checkpoint(store, wake, closing, accepted=None, drained=None):
    from .canaries import registry
    from .foundation import view
    with store.lock:
        if not getattr(store, 'starting', False):
            store.guard()
        path = store.ledger('manifests')
        lines = path.read_bytes().splitlines(keepends=True)
        previous = digest(lines[-1]) if len(lines) > 1 else None
        ledgers = {}
        for ledger in sorted(store.root.glob('*.jsonl')):
            if ledger.stem != 'manifests':
                data = ledger.read_bytes()
                ledgers[ledger.stem] = dict(offset=len(data), sha256=digest(data))
        row = dict(kind='manifest', wake=wake, ledgers=ledgers, canaries=registry(store),
                   previous=previous, foundation=view(store)['sha256'], closing=closing, at=utc_now())
        if drained is not None:
            row['drained'] = drained
        if accepted is not None:
            row['accepted'] = accepted
        result = store.append('manifests', row, 'man_')
        from .integrity import atomic
        raw = path.read_bytes()
        atomic(Path(store.config.paths.state) / 'manifest-anchor.json',
               dict(id=result['id'], sha256=digest(raw.splitlines(keepends=True)[-1]), offset=len(raw)))
        from .wake import own_auxiliary_write
        own_auxiliary_write(store, 'manifest_anchor')
        store.audit(dict(at=utc_now(), call='checkpoint', manifest=result['id'], wake=wake, landed=[], refused=[]))
        # A completed checkpoint ends replay mode for this wake's conversations.
        from .capture_http import mapping
        cursors_path = Path(store.config.paths.state) / 'cursors.json'
        if cursors_path.exists():
            cursors = json.loads(cursors_path.read_bytes())
            for conversation, registration in mapping(store).items():
                if registration['wake'] == wake and conversation in cursors:
                    cursors[conversation].pop('resweep', None)
            atomic(cursors_path, cursors)
        return result


def seal_observation(store, manifest, drained, recovered=False):
    closing = manifest['closing']
    raw = 'Learned: ' + closing['learned'] + '\nNot owed: ' + closing['not_owed']
    if closing.get('checked') is not None:
        raw += '\nChecked: ' + closing['checked']
    return internal_observation(store, 'seal', raw, dict(seal=dict(
        wake=manifest['wake'], manifest=manifest['id'], kept=closing['kept'], drained=drained,
        emergency=closing['emergency'], recovered=recovered,
        recovered_in=store.config.session.wake if recovered else None)))


def seal(store, keep, learned, not_owed, checked=None, emergency=False, landed=None):
    landed = [] if landed is None else landed
    with store.lock:
        store.guard()
        from .wake import authorized
        if store.integrity_failed or (store.integrity_findings and not authorized(store)):
            raise Refused('integrity_failed', 'Repair the ledgers before sealing.')
        if any(m['wake'] == store.config.session.wake for m in manifests(store)):
            raise Refused('already_sealed', 'A manifest already seals this wake.')
        if not isinstance(learned, str) or not learned.strip() or not isinstance(not_owed, str) or not not_owed.strip():
            raise Refused('schema', 'learned and not_owed must be nonempty strings.')
        if not_owed == 'NONE' and (not isinstance(checked, str) or not checked.strip()):
            raise Refused('not_owed_unchecked', 'NONE requires a nonempty checked description.')
        drained = drain(store)
        kept = []
        from .proposals import propose, all_records
        for index, item in enumerate(keep):
            before = set(all_records(store)[0])
            try:
                if not isinstance(item, dict) or set(item) != {'kind', 'record'} or item['kind'] not in ('thread', 'episode'):
                    raise Refused('schema', 'Each keep item needs kind thread or episode and record.')
                result = propose(store, item['kind'], item['record'])
            except Refused as error:
                current = all_records(store)[0]
                partial = [r for identifier, r in current.items() if identifier not in before]
                partial.sort(key=lambda r: r['kind'] == 'link')
                landed.extend(r['id'] for r in partial)
                raise Refused('keep_refused', f'keep[{index}]: {error.check}: {error.reason}') from error
            kept.append(result['id'])
            landed.append(result['id'])
            landed.extend(link['id'] for link in all_records(store)[1] if link['from'] == result['id'])
        closing = dict(learned=learned, not_owed=not_owed, checked=checked, kept=kept, emergency=emergency)
        manifest = checkpoint(store, store.config.session.wake, closing, accepted=getattr(store, 'accepted', None), drained=drained)
        landed.append(manifest['id'])
        observation = seal_observation(store, manifest, drained)
        landed.append(observation['id'])
        return dict(seal=observation['id'], manifest=manifest['id'], kept=kept)
