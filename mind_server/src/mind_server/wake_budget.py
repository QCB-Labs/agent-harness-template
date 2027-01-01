"""Fail-closed, atomic wake accounting under the store writer lock."""
import json
import os
import tempfile
from functools import wraps
from pathlib import Path
from .store import Refused
from .budgets import measure, size, visible, label


def read_budget(store):
    cached = getattr(store, 'memory_budget', None)
    if cached is not None and cached['wake'] == store.config.session.wake:
        return dict(cached)
    path = Path(store.config.paths.state) / 'budget.json'
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        if (not isinstance(data, dict) or set(data) != {'wake', 'bytes_spent', 'records_returned'} or
                any(type(v) is not int or v < 0 for v in data.values())):
            raise ValueError('Invalid budget shape')
    except FileNotFoundError:
        if path.exists():
            raise Refused('budget_state_unreadable', 'Cannot read budget.json.')
        data = dict(wake=store.config.session.wake, bytes_spent=0, records_returned=0)
    except (OSError, ValueError, TypeError) as error:
        raise Refused('budget_state_unreadable', 'Cannot read or parse budget.json; operator repair required.') from error
    if data['wake'] != store.config.session.wake:
        data = dict(wake=store.config.session.wake, bytes_spent=0, records_returned=0)
    return data


def write_budget(store, data):
    from .wake import soft
    if soft(store):
        store.memory_budget = dict(data)
        return
    path = Path(store.config.paths.state) / 'budget.json'
    temp = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as stream:
            temp = Path(stream.name)
            json.dump(data, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
        if hasattr(store, 'memory_budget'):
            del store.memory_budget
    except OSError as error:
        raise Refused('budget_state_unwritable', 'Cannot durably write budget.json; answer withheld.') from error
    finally:
        if temp is not None and temp.exists():
            temp.unlink()


def spent(store, data):
    return Refused('wake_budget_spent',
                   f"Wake spent {data['bytes_spent']} bytes of limits.wake_bytes {store.config.limits.wake_bytes}; "
                   f"{data['records_returned']} records of limits.recall_per_wake {store.config.limits.recall_per_wake}.",
                   'Start a new wake or ask the operator to review the allowance.')


def pack(store, answer, mode, data):
    limits = store.config.limits
    remaining = limits.wake_bytes-data['bytes_spent']
    cap = min(limits.answer_bytes, remaining)
    if mode == 'inspect':
        cap = min(cap, limits.inspect_bytes)
    left = max(0, limits.recall_per_wake-data['records_returned'])
    if mode == 'recall' and left == 0:
        raise spent(store, data)
    if mode == 'inspect':
        root = answer['record']
        candidates = [('record', root)] + [('back', v) for v in answer['back']] + [('forward', v) for v in answer['forward']]
        answer.update(record=None, back=[], forward=[], left_out=len(candidates))
        omitted = 'left_out'
    else:
        key = 'labels' if mode == 'associate' else 'records' if mode == 'recall' else 'entries'
        omitted = 'left_out' if mode in ('recall', 'associate') else 'omitted'
        candidates = [(key, v) for v in answer[key]]
        answer[omitted] += len(candidates)
        answer[key] = []
    count = 0
    def measured(value, n):
        return measure(value, remaining, left-n if mode == 'recall' else None)
    measured(answer, 0)
    if answer['bytes'] > cap:
        raise spent(store, data)
    for key, item in candidates:
        if mode == 'associate' and count >= limits.associate_entries:
            break
        if (mode == 'recall' and count >= left) or (mode == 'inspect' and count >= limits.inspect_entries):
            break
        if mode == 'recall' or (mode == 'inspect' and key == 'record'):
            item = visible(store, item)
            record = item
        elif mode == 'inspect':
            item = dict(item, record=visible(store, item['record']))
            record = item['record']
        else:
            record = None
        def trial_for(item):
            trial = dict(answer)
            trial[key] = item if key == 'record' else answer[key]+[item]
            trial[omitted] -= 1
            return measured(trial, count+1)
        trial = trial_for(item)
        # Labels depend on the per-call cap, never on the wake remainder.
        normal_cap = min(limits.answer_bytes, limits.inspect_bytes) if mode == 'inspect' else limits.answer_bytes
        if record is not None:
            single = dict(answer)
            if mode == 'inspect':
                single.update(record=None, back=[], forward=[])
            if mode == 'recall': single['records'] = [item]
            elif key == 'record': single['record'] = item
            else: single[key] = [item]
            measured(single, 1)
            if single['bytes'] > normal_cap and (mode == 'inspect' or record['kind'] == 'observation'):
                item = label(record) if mode == 'recall' or key == 'record' else dict(item, record=label(record))
                trial = trial_for(item)
        if trial['bytes'] > cap:
            break
        answer = trial
        count += 1
    return measured(answer, count), count if mode == 'recall' else 0


def budgeted(mode):
    def decorate(fn):
        @wraps(fn)
        def call(store, *args, **kwargs):
            with store.lock:
                data = read_budget(store)
                answer = fn(store, *args, **kwargs)
                answer, count = pack(store, answer, mode, data)
                write_budget(store, dict(wake=data['wake'], bytes_spent=data['bytes_spent']+answer['bytes'],
                                         records_returned=data['records_returned']+count))
                return answer
        return call
    return decorate
