"""Exact JSON answer sizes and whole-record packing."""
import json


def serialize(value):
    text = json.dumps(value)
    # A digit-width boundary can otherwise alternate between two lengths.
    # JSON permits trailing whitespace; the measured representation is padded
    # only for answer envelopes, never for stored records.
    if isinstance(value, dict) and 'wake_bytes_left' in value:
        target = value.get('bytes', 0)
        if type(target) is int:
            text += ' ' * max(0, target-len(text.encode('utf-8')))
    return text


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
        answer['bytes'] = max(answer['bytes'], count)
        answer['wake_bytes_left'] = remaining-answer['bytes']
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

