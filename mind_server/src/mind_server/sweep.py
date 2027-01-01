"""Fixture and Antigravity transcript sweeping and checkpoint-window accounting."""
from contextlib import nullcontext
import json
from pathlib import Path
from .capture_http import mapping
from .capture import event_index, observation_records, change_status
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

def transcript_path(config, registration):
    root = Path(config.capture.transcripts).resolve()
    candidate = (root / registration['transcript']).resolve()
    if (candidate == root or not candidate.is_relative_to(root)
            or registration['client'] not in ('fixture', 'antigravity')
            or candidate.exists() and not candidate.is_file()):
        raise ValueError('Transcript source is outside the configured scope.')
    return candidate


def successful_seal(row):
    if 'error' in row:
        return False
    result = row.get('result')
    if isinstance(result, str):
        try:
            result = json.loads(result)
        except ValueError:
            return False
    if not isinstance(result, dict) or result.get('isError') or result.get('refused'):
        return False
    result = result.get('structuredContent', result)
    return (isinstance(result, dict) and not result.get('refused')
            and isinstance(result.get('seal'), str) and isinstance(result.get('manifest'), str))


def audit_sweep(store, call, conversation, recovery, **details):
    store.audit(dict(at=utc_now(), call=call, conversation=conversation,
                     trusted_replay=recovery, landed=[], refused=[], **details))


def sweep(store, wake, *, conversation_only=None, fallback=False, recovery=False):
    config = store.config
    path = Path(config.paths.state) / 'cursors.json'
    lock = getattr(store, 'lock', nullcontext())
    with lock:
        cursors = json.loads(path.read_bytes()) if path.exists() else {}
        cursors_dirty = False
        gaps = []
        changed_gaps = []
        try:
            for conversation, registration in mapping(store).items():
                if registration['wake'] != wake or (conversation_only is not None and conversation != conversation_only):
                    continue
                try:
                    file = transcript_path(config, registration)
                except (OSError, ValueError, RuntimeError):
                    gaps.append({'conversation': conversation, 'reason': 'transcript_outside_scope'})
                    continue
                cursor = dict(cursors.get(conversation, {'file': str(file), 'offset': 0, 'generation': 0}))
                try:
                    data = file.read_bytes()
                except OSError:
                    gaps.append({'conversation': conversation, 'reason': 'transcript_missing'})
                    continue
                replaced = (cursor['file'] != str(file) or len(data) < cursor['offset'] or
                            cursor.get('prefix_sha256', digest(data[:cursor['offset']])) != digest(data[:cursor['offset']]))
                cursor.setdefault('generation', 0)
                conv_dirty = False
                if replaced:
                    gap = dict(conversation=conversation, reason='transcript_changed',
                               offset=cursor['offset'], prefix_sha256=cursor.get('prefix_sha256'),
                               generation=cursor['generation'])
                    already = any(row.get('gap', {}).get('reason') == 'transcript_changed'
                                  and row['gap'].get('conversation') == conversation
                                  and row['gap'].get('generation') == cursor['generation']
                                  for row in ledger_rows(store.root / 'audit.jsonl'))
                    if not already:
                        audit_sweep(store, 'sweep_gap', conversation, recovery, gap=gap)
                    changed_gaps.append(gap)
                    cursor = dict(file=str(file), offset=0, prefix_sha256=digest(b''),
                                  generation=cursor['generation'] + 1, resweep=True)
                    cursors[conversation] = cursor
                    atomic(path, cursors)
                if registration['client'] == 'antigravity':
                    from .antigravity import read
                    steps, read_gaps = read(conversation, cursor, data, file, store, fallback=fallback)
                else:
                    steps, read_gaps = read_fixture(conversation, cursor, data)
                gaps.extend(read_gaps)
                handled = bool(read_gaps)
                try:
                    for index, (row, end) in enumerate(steps):
                        tool = row['tool']
                        if tool == 'mind.seal' and successful_seal(row):
                            break
                        if tool.startswith('mind.') or tool in config.capture.ignore_tools:
                            cursor = dict(cursor, file=str(file), offset=end)
                            conv_dirty = True
                            cursors_dirty = True
                            continue
                        missing = row.get('result') is None and 'error' not in row
                        if missing and index == len(steps) - 1:
                            break
                        handled = True
                        status = 'failed' if 'error' in row else ('missing_result' if missing else 'delivered')
                        raw = None if missing else row.get('error', row.get('result'))
                        if raw is not None and not isinstance(raw, str):
                            raw = json.dumps(raw, ensure_ascii=False)
                        kind = 'self' if tool in config.memory_tools else config.capture.source_kinds.get(tool, 'site')
                        from .capture import key, TRANSITIONS
                        event = dict(client=row.get('client', 'fixture'), conversation=conversation, call=row['call'], part=row.get('part', 0))
                        group = event_index(store).get(key(event), [])
                        if cursor.get('resweep') and group and status not in TRANSITIONS[group[0]['status']]:
                            audit_sweep(store, 'sweep_replay', conversation, recovery, output={'outcome': 'replayed'})
                            cursor = dict(cursor, file=str(file), offset=end)
                            conv_dirty = True
                            cursors_dirty = True
                            continue
                        from .observations import trusted_ingest
                        try:
                            trusted_ingest(store, recovery=recovery, channel='tool:' + tool, source={'kind': kind},
                                           event=event, raw=raw, status=status, route='sweep',
                                           cards=row.get('cards'), step=row['step'])
                        except (Refused, OSError) as error:
                            gaps.append({'conversation': conversation, 'reason': str(error), 'offset': cursor['offset']})
                            break
                        cursor = dict(cursor, file=str(file), offset=end)
                        conv_dirty = True
                        cursors_dirty = True
                finally:
                    if conv_dirty:
                        cursor['prefix_sha256'] = digest(data[:cursor['offset']])
                        cursors[conversation] = cursor
                if not handled:
                    audit_sweep(store, 'sweep_read', conversation, recovery)
        finally:
            if cursors_dirty:
                atomic(path, cursors)
        for gap in gaps:
            audit_sweep(store, 'sweep_gap', gap['conversation'], recovery, gap=gap)
        return gaps + changed_gaps

def drain(store, wake=None, *, recovery=False):
    wake = store.config.session.wake if wake is None else wake
    with store.lock:
        available = store.config.capture.sweeper != 'none'
        if available:
            sweep(store, wake, fallback=True, recovery=recovery)
        gaps = []
        registrations = mapping(store)
        unresolved = False
        for row in list(observation_records(store).values()):
            registered = registrations.get(row['event']['conversation'])
            row_wake = registered['wake'] if registered else row['author']['wake']
            if row_wake != wake:
                continue
            if row['status'] in ('generated', 'unconfirmed'):
                unresolved = True
            if row['status'] == 'generated':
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
        result.update(capture=('incomplete' if gaps or unresolved else 'complete') if available else 'unavailable', gaps=gaps)
        return result
