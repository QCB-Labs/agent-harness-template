"""Preserve and name interrupted trailing appends without deleting ledger bytes."""
import hashlib
import json
import os
import tempfile
from pathlib import Path
from .server_io import append_json

_BAD = object()


def _lines(data):
    result, offset = [], 0
    for line in data.splitlines(keepends=True):
        try:
            record = json.loads(line)
        except ValueError:
            record = _BAD
        result.append((offset, line, record))
        offset += len(line)
    return result


def skipped_offsets_from_lines(lines):
    """Validate torn declarations against pre-parsed lines, returning line starts.

    Repair may have added one newline after the original bytes. No other
    unaccounted suffix and no valid JSON record may be hidden by a declaration.
    """
    by_offset = {offset: (line, record) for offset, line, record in lines}
    skipped = set()
    for declaration_offset, _, record in lines:
        if not isinstance(record, dict) or record.get('kind') != 'torn':
            continue
        ranges = record.get('ranges')
        if not isinstance(ranges, list) or not ranges:
            raise ValueError('Invalid torn ranges')
        for item in ranges:
            if not isinstance(item, dict) or set(item) != {'offset', 'length', 'sha256'}:
                raise ValueError('Invalid torn range')
            offset, length, digest = item['offset'], item['length'], item['sha256']
            if type(offset) is not int or type(length) is not int or length <= 0 or offset not in by_offset:
                raise ValueError('Invalid torn boundary')
            line, parsed = by_offset[offset]
            if (offset >= declaration_offset or parsed is not _BAD or
                    length > len(line) or line[length:] not in (b'', b'\n') or
                    hashlib.sha256(line[:length]).hexdigest() != digest):
                raise ValueError('Torn range does not match its bytes')
            skipped.add(offset)
    return skipped


def skipped_offsets(data):
    """Validate torn declarations against full original ranges, returning line starts."""
    return skipped_offsets_from_lines(_lines(data))


def repair(store, phase_hook=None):
    """Repair eligible tails only after nonblocking startup checks.

    All ledgers are preflighted before any repair. A phase hook is solely a
    crash-injection seam; production callers omit it. The caller holds the
    lifetime writer lock and handles ValueError as an integrity finding.
    """
    if getattr(store, 'integrity_failed', False) or getattr(store, 'integrity_findings', []):
        return
    plans = []
    manifests = getattr(store, 'manifests', [])
    offsets = manifests[-1]['ledgers'] if manifests else {}
    for path in sorted(store.root.glob('*.jsonl')):
        validator = getattr(store, '_validate_header', None)
        if validator is not None:
            validator(path)
        data = path.read_bytes()
        lines = _lines(data)
        skipped = skipped_offsets_from_lines(lines)
        invalid, tail = [], []
        for offset, line, record in lines:
            if offset in skipped:
                continue
            if isinstance(record, dict):
                tail = []
            elif record is not _BAD:
                raise ValueError(f'Invalid ledger record: {path.name} offset {offset}')
            else:
                tail.append((offset, line))
                if line.strip():
                    invalid.append(offset)
        tail_offsets = {offset for offset, _ in tail}
        if any(offset not in tail_offsets for offset in invalid):
            raise ValueError(f'Invalid middle ledger line: {path.name} offset {invalid[0]}')
        if not tail:
            continue
        boundary = offsets.get(path.stem, {}).get('offset', 0)
        if path.stem == 'manifests' or any(offset < boundary for offset, _ in tail):
            raise ValueError(f'Nonrepairable ledger tail: {path.name}')
        ranges = [dict(offset=offset, length=len(line), sha256=hashlib.sha256(line).hexdigest())
                  for offset, line in tail]
        plans.append((path, data, tail, ranges))
    for path, data, tail, ranges in plans:
        directory = Path(store.config.paths.state) / 'torn'
        directory.mkdir(parents=True, exist_ok=True)
        for (_, fragment), item in zip(tail, ranges):
            destination = directory / f"{path.stem}-{item['offset']}-{item['sha256']}.bin"
            if destination.exists() and destination.read_bytes() == fragment:
                continue
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(dir=directory, delete=False) as stream:
                    temporary = Path(stream.name)
                    stream.write(fragment)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, destination)
            finally:
                if temporary is not None and temporary.exists():
                    temporary.unlink()
        if phase_hook:
            phase_hook('a')
        if data and not data.endswith(b'\n'):
            with path.open('ab') as stream:
                stream.write(b'\n')
                stream.flush()
                os.fsync(stream.fileno())
        if phase_hook:
            phase_hook('b')
        append_json(path, dict(kind='torn', ranges=ranges))
        if phase_hook:
            phase_hook('c')
