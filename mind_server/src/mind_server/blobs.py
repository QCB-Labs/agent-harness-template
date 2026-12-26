"""Bounded UTF-8 byte-range reads, with fresh integrity checks."""
import hashlib
from .store import Refused
from .state import read_state
from .wake_budget import read_budget, write_budget, spent
from .budgets import measure


def verified_blob(store, ref):
    try:
        data = store.resolve_blob(ref['path']).read_bytes()
    except OSError as error:
        raise Refused('blob_missing', 'Blob is missing or unreadable.') from error
    try:
        if hashlib.sha256(data).hexdigest() != ref['sha256']:
            raise ValueError('hash mismatch')
        data.decode('utf-8')
    except (ValueError, UnicodeError) as error:
        raise Refused('blob_damaged', 'Blob hash or UTF-8 check failed.') from error
    return data


def read_blob(store, observation_id, offset=0, length=None):
    if not store.config.layers.L1:
        raise Refused('layer_disabled', 'Blob reading is disabled.')
    with store.lock:
        budget = read_budget(store)
        records, _ = read_state(store)
        record = records.get(observation_id)
        if record is None or record.get('kind') != 'observation':
            raise Refused('unknown_record', 'Observation does not exist.')
        ref = record['content'].get('bytes_ref')
        if ref is None:
            raise Refused('not_a_blob', 'Observation has inline content.')
        data = verified_blob(store, ref)
        if offset < 0 or offset >= len(data) or (length is not None and length <= 0):
            raise Refused('bad_range', 'Use a nonnegative offset before EOF and a positive length.')
        start = offset
        while start < len(data) and data[start] & 0xc0 == 0x80:
            start += 1
        if start == len(data):
            raise Refused('bad_range', 'No character starts at or after offset.')
        end = len(data) if length is None else min(len(data), offset + length)
        while end > start and end < len(data) and data[end] & 0xc0 == 0x80:
            end -= 1
        if end <= start:
            end = start + 1
            while end < len(data) and data[end] & 0xc0 == 0x80:
                end += 1
        remaining = store.config.limits.wake_bytes - budget['bytes_spent']
        cap = min(store.config.limits.answer_bytes, remaining)
        def answer(stop):
            return measure(dict(observation_id=observation_id, sha256=ref['sha256'], size=len(data),
                                offset=start, length=stop-start, text=data[start:stop].decode('utf-8'),
                                more=stop < len(data)), remaining)
        # Binary search whole-character boundaries; serialized JSON escapes count.
        boundaries = [start] + [i for i in range(start+1, end+1)
                                if i == len(data) or data[i] & 0xc0 != 0x80]
        lo, hi, best = 1, len(boundaries)-1, None
        while lo <= hi:
            mid = (lo + hi)//2
            trial = answer(boundaries[mid])
            if trial['bytes'] <= cap:
                best = trial
                lo = mid+1
            else:
                hi = mid-1
        if best is None:
            raise spent(store, budget)
        write_budget(store, dict(budget, bytes_spent=budget['bytes_spent']+best['bytes']))
        return best
