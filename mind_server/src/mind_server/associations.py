"""Agent-authored associations, separate from evidence."""
from .store import Refused, record_id
from .state import read_state
from .server_io import utc_now

TYPES = frozenset(('about', 'from', 'serves', 'cites'))
VISIBLE = frozenset(('observation', 'percept', 'episode', 'belief', 'impression', 'procedure', 'ruling', 'thread', 'commitment', 'refusal', 'event'))


def visible(store, record):
    kind = record.get('kind')
    return kind in VISIBLE and (kind in ('refusal', 'event') or getattr(store.config.layers, 'L1' if kind == 'observation' else 'L2'))


def typed_record(store, source, target, typ, reason, at=None):
    return dict(kind='link', **{'from': source}, to=target, card=None, index=None,
                type=typ, reason=reason, author=store.config.session.model_dump(), at=at or utc_now())


def automatic_from(store, record, records):
    if record.get('kind') == 'commitment':
        from .proposals import ref_id
        for ref in record.get('derived_from', []):
            target = ref_id(ref)
            if records.get(target, {}).get('kind') == 'thread':
                yield typed_record(store, record['id'], target, 'from', 'commitment derived from thread', record['at'])


def link(store, source, target, typ=None, reason=None):
    if not store.config.layers.L2:
        raise Refused('layer_disabled', 'L2 writes are disabled.')
    if not isinstance(typ, str) or typ not in TYPES:
        raise Refused('bad_type', 'Choose about, from, serves or cites.')
    if not isinstance(reason, str) or not reason.strip():
        raise Refused('schema', 'A non-empty reason is required.')
    with store.lock:
        records, links = read_state(store)
        # Status ids are intentionally absent from folded state.
        raw = {r['id']: r for rows in store.ledger_records.values() for r in rows if 'id' in r}
        for key in (source, target):
            if key not in raw:
                raise Refused('unknown_record', 'Endpoint does not exist.')
            if not visible(store, raw[key]):
                raise Refused('wrong_kind', 'Endpoint must be a visible record.')
        if source == target:
            raise Refused('self_link', 'Endpoints must differ.')
        a, b = records[source]['kind'], records[target]['kind']
        if (typ == 'from' and (a != 'commitment' or b != 'thread') or
            typ == 'serves' and (a not in ('thread', 'commitment') or b not in ('thread', 'commitment', 'ruling'))):
            raise Refused('wrong_kind', 'Kinds do not permit this relationship.')
        row = typed_record(store, source, target, typ, reason)
        identifier = record_id(row, 'lnk_')
        if any(l['id'] == identifier for l in links):
            return dict(id=identifier, duplicate=True)
        landed = store.append('links', row, 'lnk_')
        return dict(id=landed['id'], at=landed['at'])


