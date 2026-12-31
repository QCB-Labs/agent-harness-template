"""One byte-aware ledger reader and order-independent relationship fold."""
import json
from types import SimpleNamespace


def scan_ledger(path, data=None, start=0):
    """Read and JSON-parse a ledger in a single pass, collecting rows and canaries."""
    from .torn import _BAD, _lines, skipped_offsets_from_lines
    try:
        raw = path.read_bytes() if data is None else data
    except OSError as error:
        return SimpleNamespace(raw=None, lines=[], rows=[], canaries=[], parse_error=None, read_error=error)
    lines = _lines(raw)
    canaries = [line for _, line, record in lines if isinstance(record, dict) and record.get('kind') == 'canary']
    try:
        torn = skipped_offsets_from_lines(lines)
    except ValueError as error:
        return SimpleNamespace(raw=raw, lines=lines, rows=[], canaries=canaries, parse_error=error, read_error=None)
    rows = []
    parse_error = None
    for offset, line, record in lines:
        if offset in torn or not line.strip():
            continue
        if record is _BAD or not isinstance(record, dict):
            parse_error = ValueError(f'invalid ledger line: {path.name} offset {offset}')
            break
        if offset >= start and record.get('kind') not in ('ledger_header', 'torn', 'canary'):
            rows.append(record)
    return SimpleNamespace(raw=raw, lines=lines, rows=rows, canaries=canaries, parse_error=parse_error, read_error=None)


def ledger_rows(path, data=None, start=0):
    scan = scan_ledger(path, data, start=start)
    if scan.read_error is not None:
        raise scan.read_error
    if scan.parse_error is not None:
        raise scan.parse_error
    yield from scan.rows


def contest_pairs(records):
    closed = {frozenset((r['winner'], r['loser'])) for r in records.values()
              if r.get('kind') == 'event' and r.get('action') == 'resolve'}
    return [(r['id'], r['contests']) for r in records.values() if r.get('contests')
            and frozenset((r['id'], r['contests'])) not in closed]


def fold(records):
    statuses = [r for r in records.values() if r.get('kind') == 'status']
    for row in statuses:
        if row['of'] in records:
            records[row['of']]['status'] = row['status']
            records[row['of']]['route'] = row['route']
    records = {k: v for k, v in records.items() if v.get('kind') != 'status'}
    superseded = {r['supersedes'] for r in records.values() if r.get('supersedes')}
    superseded.update(r['loser'] for r in records.values() if r.get('action') == 'resolve')
    contested = {key for pair in contest_pairs(records) for key in pair}
    closed = {r['target'] for r in records.values()
              if r.get('action') in ('thread_close', 'commitment_close')}
    for identifier, record in records.items():
        if 'lifecycle' in record:
            record['lifecycle'] = ('superseded' if identifier in superseded else
                                   'contested' if identifier in contested else 'active')
        if record.get('kind') in ('thread', 'commitment'):
            record['open'] = identifier not in closed
    return records


def read_state(store):
    records, links, failed, by_ledger = {}, [], [], {}
    from .canaries import SEARCHABLE, registry, verify_canaries
    anchors = None
    anchors_error = None
    if store.config.layers.L3:
        try:
            anchors = registry(store)
        except (OSError, ValueError) as error:
            anchors_error = error
    names = set(SEARCHABLE) | {'links', 'events'} | {p.stem for p in store.root.glob('*.jsonl') if p.stem != 'audit'}
    for name in sorted(names):
        path = store.root / (name + '.jsonl')
        try:
            scan = scan_ledger(path)
            if scan.read_error is not None:
                raise scan.read_error
            if not scan.lines:
                raise ValueError(f'invalid ledger header: {path.name}')
            header = scan.lines[0][2]
            if isinstance(header, dict) and type(header.get('schema_version')) is int and header['schema_version'] != 8:
                raise ValueError(f'unsupported schema_version: {path.name}')
            if (not isinstance(header, dict) or header.get('kind') != 'ledger_header' or header.get('schema_version') != 8
                    or header.get('ledger') != path.stem):
                raise ValueError(f'invalid ledger header: {path.name}')
            if scan.parse_error is not None:
                raise scan.parse_error
            rows = scan.rows
            if name in SEARCHABLE and store.config.layers.L3:
                if anchors_error is not None:
                    raise anchors_error
                verify_canaries(anchors[name], scan.canaries, name)
        except (OSError, ValueError, KeyError):
            failed.append(name)
            continue
        by_ledger[name] = rows
        for record in rows:
            if record.get('kind') == 'link':
                links.append(record)
            if 'id' in record:
                records[record['id']] = record
    if failed:
        from .wake import refresh
        refresh(store)
    store.failed_ledgers = failed
    store.ledger_records = by_ledger
    return fold(records), links


def derived_link(record, index, ref):
    result = dict(kind='link', **{'from': record['id']},
                  to=ref if isinstance(ref, str) else ref['id'],
                  index=index, type='derived_from', reason=None, at=record['at'])
    if isinstance(ref, dict):
        result['card'] = ref['card']
    return result


def recover(store):
    """Repair derivable links first, then account for every durable id."""
    with store.lock:
        records, links = read_state(store)
        existing = {(r['from'], r['index']) for r in links if r['type'] == 'derived_from'}
        for record in records.values():
            for index, ref in enumerate(record.get('derived_from', [])):
                if (record['id'], index) not in existing:
                    link = dict(derived_link(record, index, ref), recovered=True)
                    links.append(store.append('links', link, 'lnk_'))
        from .associations import automatic_from
        from .store import record_id
        known = {r['id'] for r in links}
        for record in records.values():
            for row in automatic_from(store, record, records):
                if record_id(row, 'lnk_') not in known:
                    landed = store.append('links', dict(row, recovered=True), 'lnk_')
                    links.append(landed)
                    known.add(landed['id'])
        audited = set()
        path = store.root / 'audit.jsonl'
        if path.exists():
            for entry in ledger_rows(path):
                audited.update(entry.get('landed', []))
                audited.update(entry.get('refused', []))
        raw_records = [r for rows in store.ledger_records.values() for r in rows if 'id' in r]
        missing = list(dict.fromkeys(r['id'] for r in [*raw_records, *links] if r['id'] not in audited))
        if missing:
            store.audit(dict(call='recovery', input=None, output=None,
                             landed=missing, refused=[], recovered=True))
