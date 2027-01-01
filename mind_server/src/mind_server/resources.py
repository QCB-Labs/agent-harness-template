"""Bounded read-only views of open matters."""
from datetime import datetime
from .server_io import utc_now
from .state import read_state
from .wake_budget import budgeted


@budgeted("resource")
def open_records(store, kind):
    with store.lock:
        records, _ = read_state(store)
        current = [r for r in records.values() if r.get('kind') == kind and r['open']]
        if kind == 'thread':
            current.sort(key=lambda r: (r['at'], r['id']))
            entries = [dict(id=r['id'], at=r['at'], **r['content']) for r in current[:50]]
        else:
            now = datetime.fromisoformat(utc_now())
            current.sort(key=lambda r: (datetime.fromisoformat(r['content']['by']), r['id']))
            entries = [dict(id=r['id'], to=r['content']['to'], what=r['content']['what'],
                            by=r['content']['by'], overdue=datetime.fromisoformat(r['content']['by']) < now)
                       for r in current[:50]]
        return dict(entries=entries, omitted=max(0, len(current)-50))
