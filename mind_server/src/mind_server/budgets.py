"""Exact JSON answer sizes and whole-record packing."""
import json


def serialize(value):
    return json.dumps(value)


def size(value):
    return len(serialize(value).encode('utf-8'))


def measure(answer, remaining, records_left=None):
    answer['bytes'] = 0
    answer['wake_bytes_left'] = remaining
    if records_left is not None:
        answer['records_left'] = records_left
    for _ in range(32):
        count = size(answer)
        if count == answer['bytes'] and answer['wake_bytes_left'] == remaining-count:
            return answer
        answer['bytes'] = count
        answer['wake_bytes_left'] = remaining-count
    raise RuntimeError('Answer size did not converge')


def label(record):
    result = {key: record[key] for key in ('id', 'kind', 'at', 'lifecycle') if key in record}
    result.update(bytes=size(record), oversize=True)
    if 'bytes_ref' in record.get('content', {}):
        result['bytes_ref'] = record['content']['bytes_ref']
    return result


def visible(store, record):
    record = dict(record)
    if 'bytes_ref' in record.get('content', {}):
        record['content'] = dict(record['content'])
        record['content']['size'] = store.resolve_blob(record['content']['bytes_ref']['path']).stat().st_size
    return record


def pack_recall(store, answer):
    limits = store.config.limits
    cap = limits.answer_bytes
    remaining = limits.wake_bytes
    records_left = limits.recall_per_wake
    candidates = answer['records']
    total = len(candidates) + answer['left_out']
    answer['records'] = []
    answer['left_out'] = total
    measure(answer, remaining, records_left)
    for candidate in candidates:
        candidate = visible(store, candidate)
        trial = dict(answer, records=[candidate], left_out=total-1)
        measure(trial, remaining, records_left-1)
        if trial['bytes'] > cap and candidate['kind'] == 'observation':
            candidate = label(candidate)
        trial = dict(answer, records=answer['records']+[candidate], left_out=answer['left_out']-1)
        measure(trial, remaining, records_left-len(trial['records']))
        if trial['bytes'] > cap:
            break
        answer = trial
    return measure(answer, remaining, records_left-len(answer['records']))
