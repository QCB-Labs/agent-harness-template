"""Fixture-only transcript sweeping and checkpoint-window accounting."""
import json
from pathlib import Path
from .capture_http import mapping
from .capture import rebuild, change_status
from .state import ledger_rows
from .integrity import atomic, digest
from .server_io import utc_now
from .store import Refused

def read_fixture(conversation, cursor, data):
    """Reader interface: return complete steps with durable cursor candidates and gaps."""
    gaps = []
    steps, offset = [], cursor['offset']
    for line in data[offset:].splitlines(keepends=True):
        if not line.endswith(b'\n'):
            break
        try:
            row = json.loads(line)
            if not isinstance(row, dict) or not {'step', 'call', 'tool'} <= row.keys():
                raise ValueError('Invalid step')
        except ValueError:
            gaps.append({'conversation': conversation, 'reason': 'invalid_step', 'offset': offset})
            break
        steps.append((row, offset + len(line)))
        offset += len(line)
    return steps, gaps

def sweep(store, wake, *, conversation_only=None, fallback=False):
    config = store.config
    path = Path(config.paths.state) / 'cursors.json'
    cursors = json.loads(path.read_bytes()) if path.exists() else {}
    gaps = []
    changed_gaps = []
    for conversation, registration in mapping(store).items():
        if registration['wake'] != wake or (conversation_only is not None and conversation != conversation_only):
            continue
        file = (Path(config.capture.transcripts) / registration['transcript']).resolve()
        cursor = cursors.get(conversation, {'file': str(file), 'offset': 0, 'generation': 0})
        try:
            data = file.read_bytes()
        except OSError:
            gaps.append({'conversation': conversation, 'reason': 'transcript_missing'})
            continue
        replaced = (cursor['file'] != str(file) or len(data) < cursor['offset'] or
                    cursor.get('prefix_sha256', digest(data[:cursor['offset']])) != digest(data[:cursor['offset']]))
        cursor.setdefault('generation', 0)
        if replaced:
            gap = dict(conversation=conversation, reason='transcript_changed',
                       offset=cursor['offset'], prefix_sha256=cursor.get('prefix_sha256'),
                       generation=cursor['generation'])
            already = any(row.get('gap', {}).get('reason') == 'transcript_changed'
                          and row['gap'].get('conversation') == conversation
                          and row['gap'].get('generation') == cursor['generation']
                          for row in ledger_rows(store.root / 'audit.jsonl'))
            if not already:
                store.audit(dict(at=utc_now(), call='sweep_gap', gap=gap, landed=[], refused=[]))
            changed_gaps.append(gap)
            cursor = dict(file=str(file), offset=0, prefix_sha256=digest(b''),
                          generation=cursor['generation'] + 1, resweep=True)
            cursors[conversation] = cursor
            atomic(path,cursors)
        if registration['client'] == 'antigravity':
            from .antigravity import read
            steps, read_gaps = read(conversation, cursor, data, file, store, fallback=fallback)
        else:
            steps, read_gaps = read_fixture(conversation, cursor, data)
        gaps.extend(read_gaps)
        for index, (row, end) in enumerate(steps):
            tool = row['tool']
            if tool == 'mind.seal':
                break
            if tool.startswith('mind.') or tool in config.capture.ignore_tools:
                cursors[conversation] = dict(cursor, file=str(file), offset=end, prefix_sha256=digest(data[:end]))
                atomic(path, cursors)
                continue
            missing = row.get('result') is None and 'error' not in row
            if missing and index == len(steps) - 1:
                break
            status = 'failed' if 'error' in row else ('missing_result' if missing else 'delivered')
            raw = None if missing else row.get('error', row.get('result'))
            if raw is not None and not isinstance(raw, str):
                raw = json.dumps(raw, ensure_ascii=False)
            kind = 'self' if tool in config.memory_tools else config.capture.source_kinds.get(tool, 'site')
            from .capture import key, TRANSITIONS
            rebuild(store)
            event = dict(client=row.get('client', 'fixture'), conversation=conversation, call=row['call'], part=row.get('part',0))
            group = store.event_index.get(key(event), [])
            if cursor.get('resweep') and group and status not in TRANSITIONS[group[0]['status']]:
                store.audit(dict(at=utc_now(), call='sweep_replay', output={'outcome':'replayed'}, landed=[], refused=[]))
                cursors[conversation] = dict(cursor, file=str(file), offset=end, prefix_sha256=digest(data[:end]))
                atomic(path,cursors)
                continue
            from .observations import trusted_ingest
            try:
                trusted_ingest(store, channel='tool:' + tool, source={'kind': kind}, event=event, raw=raw, status=status, route='sweep', cards=row.get('cards'), step=row['step'])
            except (Refused, OSError) as error:
                gaps.append({'conversation': conversation, 'reason': str(error), 'offset': cursor['offset']})
                break
            cursors[conversation] = dict(cursor, file=str(file), offset=end, prefix_sha256=digest(data[:end]))
            atomic(path, cursors)
            cursor = cursors[conversation]
    for gap in gaps:
        store.audit(dict(at=utc_now(), call='sweep_gap', gap=gap, landed=[], refused=[]))
    return gaps + changed_gaps

def drain(store, wake=None):
    wake = store.config.session.wake if wake is None else wake
    with store.lock:
        available = store.config.capture.sweeper != 'none'
        if available:
            sweep(store, wake, fallback=True)
        gaps = []
        registrations = mapping(store)
        for row in rebuild(store).values():
            registered = registrations.get(row['event']['conversation'])
            row_wake = registered['wake'] if registered else row['author']['wake']
            if row_wake == wake and row['status'] == 'generated':
                status = change_status(store, row, 'unconfirmed', 'drain')
                store.audit(dict(at=utc_now(), call='drain', landed=[status['id']], refused=[]))
        from .sealing import manifests
        previous = manifests(store)
        offsets = previous[-1]['ledgers'] if previous else {}
        result = {name: 0 for name in ('boundary', 'hook', 'sweep', 'recovered', 'duplicates', 'variants', 'deferred', 'failed', 'missing_result', 'unconfirmed', 'late_confirmations', 'late_arrivals', 'replayed')}
        for name in ('observations', 'audit'):
            path = store.root / (name + '.jsonl')
            data = path.read_bytes()
            for row in ledger_rows(path, data, start=offsets.get(name, {}).get('offset', 0)):
                if name == 'observations':
                    if row.get('kind') == 'observation' and row.get('event'):
                        if row['route'] in result:
                            result[row['route']] += 1
                        result['variants'] += bool(row.get('variant_of'))
                        if row['status'] in ('failed', 'missing_result'):
                            result[row['status']] += 1
                    elif row.get('kind') == 'status' and row['status'] == 'unconfirmed':
                        result['unconfirmed'] += 1
                else:
                    outcome = row.get('output', {}).get('outcome') if isinstance(row.get('output'), dict) else None
                    result['replayed'] += outcome == 'replayed'
                    result['duplicates'] += outcome in ('duplicate', 'variant_duplicate', 'status')
                    result['late_arrivals'] += bool(row.get('late'))
                    result['late_confirmations'] += bool(row.get('late_confirmation'))
                    result['deferred'] += bool(row.get('deferred'))
                    if row.get('gap') and row['gap'] not in gaps:
                        gaps.append(row['gap'])
        if not available and not any(result.values()):
            return {'capture': 'unavailable'}
        result.update(capture=('incomplete' if gaps else 'complete') if available else 'unavailable', gaps=gaps)
        return result
