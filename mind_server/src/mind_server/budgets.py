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


def schema_reason(error):
    """Only location and schema expectation; never render the supplied instance."""
    if hasattr(error, 'absolute_path'):
        path = '.'.join(map(str, error.absolute_path)) or '$'
        expected = error.schema.get('type', error.validator)
        return f'{path}: expected {expected}'[:300]
    if hasattr(error, 'errors'):
        first = error.errors(include_input=False)[0]
        path = '.'.join(map(str, first['loc'])) or '$'
        return f"{path}: expected {first['type']}"[:300]
    return '$: expected valid schema fields'


def bounded(answer, cap):
    if size(answer) <= cap:
        return answer
    if not isinstance(answer, dict):
        return dict(refused=True, failed_check='answer_too_large')
    result = {k:v for k,v in answer.items() if k not in ('bytes','wake_bytes_left','records_left')}
    for key, value in list(result.items()):
        if isinstance(value, list) and size(result) > cap:
            total = len(value)
            low, high = 0, total
            result[key+'_count'] = total
            while low < high:
                middle = (low+high+1)//2
                trial = dict(result, **{key:value[:middle], 'left_out':total-middle})
                if size(trial) <= cap:
                    low = middle
                else:
                    high = middle-1
            result[key], result['left_out'] = value[:low], total-low
    if size(result) <= cap:
        return result
    # Oversized nested metadata is reported as omitted, never partially presented as evidence.
    for key in sorted(result, key=lambda k:size(result[k]), reverse=True):
        if isinstance(result[key], (dict,list,str)):
            result[key] = dict(omitted=True)
        if size(result) <= cap:
            return result
    return dict(refused=True, failed_check='answer_too_large')
