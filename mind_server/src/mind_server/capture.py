"""Event identity and append-only capture status transitions."""
import hashlib
import json
import re
from .budgets import schema_reason
from .server_io import utc_now
from .store import Refused
from .state import ledger_rows

TRANSITIONS = {'generated': {'delivered', 'failed', 'unconfirmed'}, 'unconfirmed': {'delivered'}, 'missing_result': {'delivered', 'failed'}, 'delivered': set(), 'failed': set()}

def payload_hash(data):
    try:
        text = data.decode('utf-8')
    except UnicodeDecodeError:
        return hashlib.sha256(data).hexdigest()
    try:
        value = json.loads(text)
    except ValueError:
        value = None
    if isinstance(value, dict):
        value.pop('observation_id', None)
        data = json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
    else:
        data = re.sub(r'(?:\r?\n|^)observation: obs_[0-9a-f]{16}$', '', text).encode('utf-8')
    return hashlib.sha256(data).hexdigest()

def key(event):
    return tuple(event[k] for k in ('client', 'conversation', 'call', 'part'))

def apply_row(index, records, row):
    kind = row.get('kind')
    if kind == 'alias':
        index[key(row['event'])] = index.get(key(row['target']), [])
    elif kind == 'status':
        if row['of'] in records:
            records[row['of']]['status'] = row['status']
            records[row['of']]['seen'].add(row['status'])
    elif kind == 'observation' and row.get('event'):
        record = dict(row, seen={row['status']})
        records[row['id']] = record
        group = index.setdefault(key(row['event']), [])
        if row.get('resolves'):
            group[:] = [record, *group]
        else:
            group.append(record)


def rebuild(store):
    index, records = {}, {}
    path = store.root / 'observations.jsonl'
    if path.exists():
        for row in ledger_rows(path):
            apply_row(index, records, row)
    store.event_index = index
    store.observation_records = records
    return records


def observation_records(store):
    records = getattr(store, 'observation_records', None)
    return rebuild(store) if records is None else records


def event_index(store):
    index = getattr(store, 'event_index', None)
    if index is None:
        rebuild(store)
        index = store.event_index
    return index

def change_status(store, row, status, route, by=None, *, recovery=False):
    if status in row['seen']:
        return None
    if status not in TRANSITIONS[row['status']]:
        raise Refused('refused_transition', 'Status transition is not allowed.', observation_id=row['id'])
    fields = dict(kind='status', of=row['id'], status=status, route=route, at=utc_now())
    if recovery:
        fields['trusted_replay'] = True
    if by:
        fields['by'] = by
    result = store.append('observations', fields, 'sts_')
    row['seen'].add(status)
    row['status'] = status
    return result

def capture(store, *, channel, source, event, status, route, raw, bytes_ref, cards, step, recovery=False):
    with store.lock:
        store.guard_fast()
        from .observations import write_observation, BytesRef
        index = event_index(store)
        if route == 'hook' and step is not None and key(event) not in index:
            fallback_key = (event['client'], event['conversation'], 'step-' + str(step), event['part'])
            fallback = next((row for row in index.get(fallback_key, ())
                             if row.get('step') == step
                             and row['event']['call'] == 'step-' + str(step)), None)
            if fallback:
                store.append('observations', dict(kind='alias', event=event, target=fallback['event'], at=utc_now()), 'als_')
        if status == 'missing_result':
            if raw is not None or bytes_ref is not None:
                raise Refused('schema', 'missing_result has no payload.')
            digest = None
        else:
            if (raw is None) == (bytes_ref is None):
                raise Refused('content_choice', 'Supply exactly one payload.')
            if raw is not None:
                if not isinstance(raw, str):
                    raise Refused('schema', 'raw must be text.')
                data = raw.encode('utf-8')
            else:
                try:
                    ref = BytesRef.model_validate(bytes_ref)
                except ValueError as error:
                    raise Refused('schema', schema_reason(error)) from error
                path = store.resolve_blob('blobs/' + ref.sha256)
                if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != ref.sha256:
                    raise Refused('invalid_blob', 'Blob is missing or does not match.')
                data = path.read_bytes()
            digest = payload_hash(data)
        group = index.get(key(event), [])
        if route == 'hook' and group:
            boundary = next((row for row in group if not row['content'].get('missing')
                             and (row['route'] == 'boundary' or row['event']['call'] != event['call'])), None)
            if boundary is not None and status in ('missing_result', 'failed'):
                changed = change_status(store, boundary, 'failed' if status == 'failed' else 'delivered',
                                        route, recovery=recovery)
                return {'id': boundary['id'], 'outcome': 'status' if changed else 'duplicate'}, ([changed['id']] if changed else [])
        if status == 'missing_result' and group and not any(row['content'].get('missing') for row in group):
            return {'id': next(row['id'] for row in group if not row['content'].get('missing')), 'outcome': 'duplicate'}, []
        same = next((r for r in group if r['payload_hash'] == digest), None)
        if same:
            changed = change_status(store, same, status, route, recovery=recovery)
            return {'id': same['id'], 'outcome': 'status' if changed else ('variant_duplicate' if same.get('variant_of') else 'duplicate')}, ([changed['id']] if changed else [])
        fields = {'payload_hash': digest}
        if recovery:
            fields['trusted_replay'] = True
        from .capture_http import mapping
        registration = mapping(store).get(event['conversation'])
        if registration is not None:
            fields['author'] = dict(store.config.session.model_dump(),
                                    wake=registration['wake'], session=registration['conversation'])
        placeholder = group[0] if group and group[0]['content'].get('missing') else None
        if placeholder:
            if status not in ('delivered', 'failed'):
                raise Refused('refused_transition', 'A missing result resolves as delivered or failed.', observation_id=placeholder['id'])
            fields['resolves'] = placeholder['id']
        elif group:
            fields['variant_of'] = group[0]['id']
        if step is not None:
            fields['step'] = step
        result = write_observation(store, channel=channel, source=source, raw=raw, bytes_ref=bytes_ref, event=event, status=status, route=route, cards=cards, capture_fields=fields)
        landed = [result['id']]
        if placeholder:
            landed.append(change_status(store, placeholder, status, route, by=result['id'],
                                        recovery=recovery)['id'])
        return {'id': result['id'], 'outcome': 'variant' if 'variant_of' in fields else 'new'}, landed


def recover_resolutions(store):
    """Finish the derivable second append of a durable resolves observation."""
    records = observation_records(store)
    for row in list(records.values()):
        placeholder = records.get(row.get('resolves'))
        if placeholder and placeholder['status'] == 'missing_result':
            change_status(store, placeholder, row['status'], 'recovered', by=row['id'],
                          recovery=row.get('trusted_replay') is True)
