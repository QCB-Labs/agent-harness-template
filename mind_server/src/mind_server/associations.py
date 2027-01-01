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


def preview(record):
    content = record.get('content', {})
    if record['kind'] == 'observation':
        if content.get('missing'):
            return '<missing>'
        if 'bytes_ref' in content:
            return '<blob>'
        return content.get('raw', '<missing>')[:80]
    return next((content[k][:80] for k in ('statement','reading','text','question','what','decision')
                 if isinstance(content.get(k), str) and content[k]), '')


from .wake_budget import budgeted


@budgeted('associate')
def associate(store, identifier, rels=None, depth=2):
    if not store.config.layers.L2:
        raise Refused('layer_disabled', 'L2 reads are disabled.')
    if type(depth) is not int or not 1 <= depth <= 3:
        raise Refused('bad_depth', 'Depth must be between 1 and 3.')
    if rels is not None and (not isinstance(rels, list) or any(not isinstance(r,str) or r not in TYPES for r in rels)):
        raise Refused('bad_type', 'Choose about, from, serves or cites.')
    selected = TYPES if rels is None else set(rels)
    records, links = read_state(store)
    records = {k:r for k,r in records.items() if visible(store,r) and r.get('lifecycle') != 'superseded'}
    if identifier not in records:
        raise Refused('unknown_record', 'Root must be a live visible record.')
    adjacency = {}
    for edge in links:
        a,b = edge['from'],edge['to']
        if edge['type'] in selected and a in records and b in records:
            adjacency.setdefault(a,[]).append((b,edge,'outgoing'))
            adjacency.setdefault(b,[]).append((a,edge,'incoming'))
    # Heap order makes the first visit the shortest, then lexicographically
    # smallest sequence of link ids. No traversal passes a superseded record.
    import heapq
    queue = [(0,(),identifier,[identifier],None,None)]
    seen, labels = set(), []
    while queue:
        hops, ids, key, path, edge, direction = heapq.heappop(queue)
        if key in seen:
            continue
        seen.add(key)
        if hops:
            row = records[key]
            labels.append(dict(id=key,kind=row['kind'],at=row['at'],lifecycle=row.get('lifecycle','active'),
                               type=edge['type'],direction=direction,hops=hops,strength=0.5**(hops-1),
                               reason=edge['reason'],path=path,preview=preview(row)))
        if hops < depth:
            for other, edge, direction in adjacency.get(key,[]):
                if other not in seen:
                    heapq.heappush(queue,(hops+1,ids+(edge['id'],),other,path+[other],edge,direction))
    labels.sort(key=lambda l:l['id'])
    labels.sort(key=lambda l:l['at'],reverse=True)
    labels.sort(key=lambda l:l['strength'],reverse=True)
    return dict(**{'from':identifier},labels=labels,left_out=0)
