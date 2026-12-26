"""Deterministic search of the explicitly searchable ledgers."""
from datetime import datetime, timedelta
from .state import read_state
from .server_io import utc_now
from .store import Refused
from .wake_budget import budgeted

SEARCHABLE = {'observations': ('observation',), 'percepts': ('percept',),
              'episodes': ('episode',), 'beliefs': ('belief', 'impression', 'procedure'),
              'rulings': ('ruling',), 'threads': ('thread',),
              'commitments': ('commitment',), 'refusals': ('refusal',)}


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


def utc(value):
    try:
        result = datetime.fromisoformat(value)
        if result.tzinfo is None or result.utcoffset() != timedelta(0):
            raise ValueError()
        return result
    except (ValueError, TypeError) as error:
        raise Refused('schema', 'since must be an ISO 8601 UTC time.') from error


@budgeted("recall")
def recall(store, query, ledgers=None, kinds=None, since=None, include_superseded=False, limit=None):
    maximum = store.config.limits.recall_per_call
    limit = maximum if limit is None else limit
    if not 1 <= limit <= maximum:
        raise Refused('over_budget', f'limits.recall_per_call is {maximum}; limit must be 1 to {maximum}.')
    selected = list(SEARCHABLE) if ledgers is None else list(dict.fromkeys(ledgers))
    allowed = {k for values in SEARCHABLE.values() for k in values}
    if any(l not in SEARCHABLE for l in selected) or (kinds is not None and any(k not in allowed for k in kinds)):
        raise Refused('not_searchable', 'Only searchable ledgers and kinds may be named.')
    start = utc(since) if since is not None else None
    off = [l for l in selected if l != 'refusals' and not getattr(store.config.layers, 'L1' if l == 'observations' else 'L2')]
    on = [l for l in selected if l not in off]
    with store.lock:
        state, _ = read_state(store)
        candidates = []
        for ledger in on:
            if ledger in store.failed_ledgers:
                continue
            for row in store.ledger_records[ledger]:
                if row.get('kind') not in SEARCHABLE[ledger] or (kinds is not None and row['kind'] not in kinds):
                    continue
                record = dict(state[row['id']])
                if start is not None and utc(record['at']) < start:
                    continue
                record.setdefault('lifecycle', 'active')
                candidates.append(record)
        needle = query.casefold()
        matched, excluded = [], 0
        for record in candidates:
            if not include_superseded and record['lifecycle'] == 'superseded':
                continue
            content = record.get('content', {})
            ref = content.get('bytes_ref')
            values = list(strings({key: value for key, value in content.items() if key != 'bytes_ref'}))
            if ref is not None:
                from .blobs import verified_blob
                try:
                    values.append(verified_blob(store, ref).decode('utf-8'))
                except Refused:
                    excluded += 1
            if any(needle in value.casefold() for value in values):
                matched.append(record)
        matched.sort(key=lambda r: (utc(r['at']), r['id']), reverse=True)
        answer = dict(space=dict(ledgers=on, off=off, kinds=kinds, since=since, include_superseded=include_superseded, until=utc_now(),
                               scanned=len(candidates), matched=len(matched)),
                    records=matched[:limit], left_out=max(0, len(matched)-limit))
        if excluded:
            answer['space']['unsearched_blobs'] = excluded
            answer.update(degraded=True, failed=['blobs'])
        from .wake import soft
        if soft(store):
            answer.update(degraded=True, failed=sorted(store.failed_ledgers))
        if store.config.layers.L3:
            failed = sorted(set(store.failed_ledgers) & (set(on) | {'links', 'events'}))
            from .wake import soft
            if failed or soft(store):
                answer.update(degraded=True, failed=failed)
            elif not matched and not excluded:
                from .tokens import mint
                mint(store, answer, query)
        return answer
