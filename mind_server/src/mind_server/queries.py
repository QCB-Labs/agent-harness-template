"""Read-only graph folds; ledger bytes never change on reads."""
from collections import deque
from .proposals import all_records, ref_id
from .store import Refused
from .wake_budget import budgeted


@budgeted("inspect")
def inspect(store, identifier, depth):
    if depth < 1 or depth > 5:
        raise Refused('bad_depth','Depth must be between 1 and 5.')
    with store.lock:
        records, links = all_records(store)
        if identifier not in records:
            raise Refused('unknown_record','Record does not exist.')
        forward = {}
        for link in links:
            if link['type'] != 'derived_from':
                continue
            forward.setdefault(link['to'], []).append(link)
        def folded(key):
            return dict(records[key], used_in=list(dict.fromkeys(l['from'] for l in forward.get(key, []))))
        def walk(direction):
            queue = deque([(identifier,0)])
            seen, answer = {identifier}, []
            while queue:
                current, hops = queue.popleft()
                if hops == depth:
                    continue
                if direction == 'back':
                    edges = [(ref_id(ref), ref) for ref in records[current].get('derived_from', [])]
                else:
                    edges = [(l['from'], {'id':l['from'],'card':l['card']} if 'card' in l else l['from'])
                             for l in forward.get(current, [])]
                for key, via in edges:
                    if key in seen:
                        continue
                    seen.add(key)
                    answer.append(dict(record=folded(key), via=via, hops=hops+1))
                    queue.append((key,hops+1))
            return answer
        return dict(record=folded(identifier), back=walk('back'), forward=walk('forward'), depth=depth)


@budgeted("recent")
def recent_observations(store, limit):
    if not 1 <= limit <= 20:
        raise Refused('bad_limit','Limit must be between 1 and 20.')
    with store.lock:
        records, _ = all_records(store)
        current = [r for r in records.values() if r['kind']=='observation'
                   and r['author']['wake']==store.config.session.wake]
        current.sort(key=lambda r:r['at'], reverse=True)
        entries = [dict(id=r['id'], tool=r['provenance']['channel'], at=r['at'], status=r['status'],
                     preview=r['content']['raw'][:80] if 'raw' in r['content'] else '<blob>')
                for r in current[:limit]]

        return dict(entries=entries, omitted=max(0, len(current)-limit))
