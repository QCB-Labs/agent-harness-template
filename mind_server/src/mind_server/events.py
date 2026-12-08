"""Validated single-record lifecycle events."""
from .state import read_state, contest_pairs
from .store import Refused
from .server_io import utc_now

COGNITION = ('belief', 'impression', 'procedure')


def event(store, action, **fields):
    landed = store.append('events', dict(kind='event', action=action, at=utc_now(),
                          author=store.config.session.model_dump(), **fields), 'evt_')
    return dict(id=landed['id'], at=landed['at'])


def resolve(store, winner, loser, reason):
    if not store.config.layers.L2:
        raise Refused('layer_disabled', 'Lifecycle writes are disabled.')
    with store.lock:
        records, _ = read_state(store)
        for identifier in (winner, loser):
            if identifier not in records:
                raise Refused('unknown_record', 'Target does not exist.')
            if records[identifier]['kind'] not in COGNITION:
                raise Refused('wrong_kind', 'Target must be cognition.')
        if any(records[i]['lifecycle'] == 'superseded' for i in (winner, loser)):
            raise Refused('cannot_resolve', 'Supersession is final.')
        if not any(set(pair) == {winner, loser} for pair in contest_pairs(records)):
            raise Refused('no_contest', 'No open contest between these records.')
        return event(store, 'resolve', winner=winner, loser=loser, reason=reason)


def close(store, kind, identifier, how, **extra):
    if not store.config.layers.L2:
        raise Refused('layer_disabled', 'Lifecycle writes are disabled.')
    with store.lock:
        records, _ = read_state(store)
        if identifier not in records:
            raise Refused('unknown_record', 'Target does not exist.')
        record = records[identifier]
        if record['kind'] != kind:
            raise Refused('wrong_kind', 'Target has the wrong kind.')
        if not record['open']:
            raise Refused('already_closed', 'Target is already closed.')
        if kind == 'commitment' and how == 'done':
            evidence = extra.get('evidence') or []
            if not evidence or any(i not in records for i in evidence):
                raise Refused('no_evidence', 'Done requires existing evidence records.')
        return event(store, kind + '_close', target=identifier, how=how, **extra)
