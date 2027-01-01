"""Closing words, consistent byte checkpoints, and trusted server observations."""
import json
from pathlib import Path
from .server_io import utc_now
from .store import Refused
from .integrity import digest


def drain(store, wake=None, *, recovery=False):
    from .sweep import drain as capture_drain
    return capture_drain(store, wake, recovery=recovery)


def internal_observation(store, channel, raw, content, *, author=None):
    return store.append('observations', dict(
        kind='observation', at=utc_now(), author=author or store.config.session.model_dump(),
        domain=['system'], derived_from=[],
        provenance=dict(type='direct_observation', channel=channel,
                        source={'kind': 'self' if channel == 'seal' else 'system'}),
        authority=dict(instruction=False, factual_evidence=channel != 'seal'), external_origin=channel == 'seal',
        lifecycle='active', carried_types=['direct_observation'],
        content=dict(raw=raw, **content), event=None, status='delivered', route='server'), 'obs_')


def manifests(store):
    from .state import ledger_rows
    from .store import stat_key
    path = store.root / 'manifests.jsonl'
    cache = getattr(store, '_file_cache', None)
    sk = stat_key(path)
    if cache is not None:
        entry = cache.get('manifests')
        if entry is not None and entry[0] == sk:
            return list(entry[1])
    rows = list(ledger_rows(path)) if path.exists() else []
    if cache is not None:
        cache['manifests'] = (stat_key(path), list(rows))
    return rows


def checkpoint(store, wake, closing, accepted=None, drained=None, *, before_manifest=None):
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
        if before_manifest is not None:
            before_manifest()
        result = store.append('manifests', row, 'man_')
        from .integrity import atomic
        raw = path.read_bytes()
        anchor_path = Path(store.config.paths.state) / 'manifest-anchor.json'
        atomic(anchor_path,
               dict(id=result['id'], sha256=digest(raw.splitlines(keepends=True)[-1]), offset=len(raw)))
        if hasattr(store, '_record_aux_stat'):
            store._record_aux_stat(anchor_path)
        from .wake import own_auxiliary_write
        own_auxiliary_write(store, 'manifest_anchor')
        store.audit(dict(at=utc_now(), call='checkpoint', manifest=result['id'], wake=wake, landed=[], refused=[]))
        end_replay(store, wake)
        return result


def end_replay(store, wake):
    from .integrity import atomic
    from .capture_http import mapping
    cursors_path = Path(store.config.paths.state) / 'cursors.json'
    if cursors_path.exists():
        cursors = json.loads(cursors_path.read_bytes())
        for conversation, registration in mapping(store).items():
            if registration['wake'] == wake and conversation in cursors:
                cursors[conversation].pop('resweep', None)
        atomic(cursors_path, cursors)


def seal_observation(store, manifest, drained, recovered=False, recovered_in=None, author=None):
    closing = manifest['closing']
    raw = 'Learned: ' + closing['learned'] + '\nNot owed: ' + closing['not_owed']
    if closing.get('checked') is not None:
        raw += '\nChecked: ' + closing['checked']
    return internal_observation(store, 'seal', raw, dict(seal=dict(
        wake=manifest['wake'], manifest=manifest['id'], kept=closing['kept'], drained=drained,
        emergency=closing['emergency'], recovered=recovered,
        recovered_in=(store.config.session.wake if recovered_in is None else recovered_in) if recovered else None)),
        author=author)


def pending_path(store):
    return Path(store.config.paths.state) / f'closing-{store.config.session.wake}.json'


def finish(store, path, plan, landed, *, recovered=False, recovered_in=None, author=None, before_manifest=None):
    from .integrity import atomic
    from .proposals import land, all_records
    from .capture_http import mapping
    wake = store.config.session.wake
    _, invalid = closing_plans(store)
    if invalid:
        raise Refused('closing_invalid', 'Repair the invalid closing plan before sealing.')
    manifest = next((m for m in manifests(store) if m['wake'] == wake), None)
    if before_manifest is None and manual_plan(plan, mapping(store)):
        raise Refused('manual_seal_pending', 'Retry offline with --seal and --confirm.')
    if manifest is None:
        # A retry can include capture that arrived after the previous drain.
        drained = drain(store, recovery=recovered)
        kept = []
        for index, prepared in enumerate(plan['prepared']):
            try:
                result = land(store, prepared, retry=True)
            except Refused as error:
                from .store import record_id
                identifier = record_id(prepared[2], prepared[1])
                records, links = all_records(store)
                if identifier in records:
                    landed.append(identifier)
                    landed.extend(link['id'] for link in links if link['from'] == identifier)
                raise Refused('keep_refused', f'keep[{index}]: {error.check}: {error.reason}') from error
            kept.append(result['id'])
            landed.append(result['id'])
            landed.extend(link['id'] for link in all_records(store)[1] if link['from'] == result['id'])
        guard = {} if before_manifest is None else {"before_manifest": before_manifest}
        manifest = checkpoint(store, wake, dict(plan['closing'], kept=kept),
                              accepted=getattr(store, 'accepted', None), drained=drained, **guard)
    from .state import ledger_rows
    audit_path = store.root / 'audit.jsonl'
    audit = list(ledger_rows(audit_path))
    if not any(row.get('call') == 'checkpoint' and row.get('manifest') == manifest['id'] for row in audit):
        store.audit(dict(at=utc_now(), call='checkpoint', manifest=manifest['id'], wake=wake, landed=[], refused=[]))
    if store.anchor_repair is not None:
        anchor_path = Path(store.config.paths.state) / 'manifest-anchor.json'
        atomic(anchor_path, store.anchor_repair)
        if hasattr(store, '_record_aux_stat'):
            store._record_aux_stat(anchor_path)
        from .wake import own_auxiliary_write
        own_auxiliary_write(store, 'manifest_anchor')
    end_replay(store, wake)
    landed.append(manifest['id'])
    observation = finish_observation(store, manifest, recovered=recovered, recovered_in=recovered_in, author=author)
    landed.append(observation['id'])
    audited = any(row.get('call') == 'seal/complete' and row.get('manifest') == manifest['id']
                  for row in audit)
    if not audited:
        store.audit(dict(at=utc_now(), call='seal/complete', manifest=manifest['id'], landed=landed, refused=[]))
    path.unlink(missing_ok=True)
    if hasattr(store, 'record_file_stats'):
        store.record_file_stats()
    return dict(seal=observation['id'], manifest=manifest['id'], kept=manifest['closing']['kept'])


def finish_observation(store, manifest, *, recovered, recovered_in=None, author=None):
    from .state import ledger_rows
    path = store.root / 'observations.jsonl'
    existing = next((row for row in ledger_rows(path)
                     if row.get('content', {}).get('seal', {}).get('manifest') == manifest['id']), None) if path.exists() else None
    return existing or seal_observation(store, manifest, manifest.get('drained', {'capture': 'unavailable'}),
                                        recovered=recovered, recovered_in=recovered_in, author=author)


def validate_closing(learned, not_owed, checked, emergency):
    if not isinstance(learned, str) or not learned.strip() or not isinstance(not_owed, str) or not not_owed.strip():
        raise Refused('schema', 'learned and not_owed must be nonempty strings.')
    if not isinstance(checked, (str, type(None))) or type(emergency) is not bool:
        raise Refused('schema', 'checked must be a string or null and emergency must be a boolean.')
    if not_owed == 'NONE' and (not isinstance(checked, str) or not checked.strip()):
        raise Refused('not_owed_unchecked', 'NONE requires a nonempty checked description.')


def closing_plans(store):
    from .wake import emergency_request
    from .config import Session
    from .proposals import KINDS
    from .capture_http import mapping
    try:
        registered = {row['wake']: row['conversation'] for row in mapping(store).values()}
    except (OSError, ValueError):
        # The registry integrity check reports this independently.
        registered = {}
    plans, findings = {}, []
    for path in sorted(Path(store.config.paths.state).glob('closing-*.json')):
        try:
            plan = json.loads(path.read_bytes())
            author = Session.model_validate(plan['author'])
            if path.name != f'closing-{author.wake}.json':
                raise ValueError('Closing filename must match its wake number.')
            if author.wake in registered and author.session != registered[author.wake]:
                raise ValueError('Closing author must match the registered conversation.')
            closing = plan['closing']
            validate_closing(closing['learned'], closing['not_owed'], closing['checked'], closing['emergency'])
            if 'manual' in plan and type(plan['manual']) is not bool:
                raise ValueError('Closing manual marker must be boolean.')
            request = plan['request']
            for field in ('learned', 'not_owed', 'checked', 'emergency'):
                requested, saved = request[field], closing[field]
                if type(requested) is not type(saved) or requested != saved:
                    raise ValueError('Saved closing must match its request.')
            if not isinstance(plan['prepared'], list):
                raise ValueError('Invalid closing plan.')
            if plan.get('manual') and (request != emergency_request() or plan['prepared']):
                raise ValueError('Manual plan must contain only the emergency closing request.')
            for ledger, prefix, row in plan['prepared']:
                kind = row['kind']
                if (kind not in ('episode', 'thread') or (ledger, prefix) != KINDS[kind][:2]
                        or row['author'] != plan['author'] or not isinstance(row['at'], str)
                        or not isinstance(row['content'], dict) or not isinstance(row['derived_from'], list)
                        or any(not isinstance(ref, str) and
                               (not isinstance(ref, dict) or not all(isinstance(ref.get(key), str)
                                                                    for key in ('id', 'card')))
                               for ref in row['derived_from'])):
                    raise ValueError('Invalid prepared closing record.')
            plans[author.wake] = plan
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            findings.append(dict(kind='closing_invalid', path=path.name))
    return plans, findings


def manual_plan(plan, registered):
    from .wake import emergency_request

    if 'manual' in plan:
        return plan['manual']
    # Legacy offline plans have the canonical emergency request and a
    # registered author. Older standalone automatic plans can share the request.
    return (plan['author']['session'] in registered
            and plan['request'] == emergency_request())


def resume_closings(store, plans):
    from .capture_http import mapping
    registered = mapping(store)
    for wake, plan in sorted(plans.items()):
        if manual_plan(plan, registered):
            continue
        author = plan['author']
        observation_author = None if author['session'] in registered else store.config.session.model_dump()
        recover_wake(store, wake, author['session'], observation_author=observation_author, plan=plan)


def recover_wake(store, wake, conversation, *, observation_author=None, plan, before_manifest=None):
    session = store.config.session
    previous = session.wake, session.session
    session.wake, session.session = wake, conversation
    try:
        return finish(store, pending_path(store), plan, [], recovered=True, recovered_in=previous[0],
               author=observation_author, before_manifest=before_manifest)
    finally:
        session.wake, session.session = previous


def seal(store, keep, learned, not_owed, checked=None, emergency=False, landed=None):
    landed = [] if landed is None else landed
    with store.lock:
        store.guard()
        path = pending_path(store)
        request = dict(keep=keep, learned=learned, not_owed=not_owed, checked=checked, emergency=emergency)
        if path.exists():
            plan = json.loads(path.read_bytes())
            if plan.get('request') != request:
                raise Refused('seal_in_progress', 'Retry the same closing request.')
            return finish(store, path, plan, landed)
        if any(m['wake'] == store.config.session.wake for m in manifests(store)):
            raise Refused('already_sealed', 'A manifest already seals this wake.')
        validate_closing(learned, not_owed, checked, emergency)
        from .capture_http import mapping
        if any(row['wake'] == store.config.session.wake and row['conversation'] != store.config.session.session
               for row in mapping(store).values()):
            raise Refused('closing_invalid', 'Closing author must match the registered conversation.')
        from .proposals import prepare
        prepared = []
        for index, item in enumerate(keep):
            try:
                if not isinstance(item, dict) or set(item) != {'kind', 'record'} or item['kind'] not in ('thread', 'episode'):
                    raise Refused('schema', 'Each keep item needs kind thread or episode and record.')
                prepared.append(prepare(store, item['kind'], item['record']))
            except Refused as error:
                raise Refused('keep_refused', f'keep[{index}]: {error.check}: {error.reason}') from error
        # Pin the validated rows (including their timestamps) before any durable closing write.
        from .integrity import atomic
        closing = dict(learned=learned, not_owed=not_owed, checked=checked, emergency=emergency)
        plan = dict(request=request, closing=closing, prepared=prepared,
                    author=store.config.session.model_dump(), manual=False)
        atomic(path, plan)
        if hasattr(store, 'record_file_stats'):
            store.record_file_stats()
        return finish(store, path, plan, landed)
