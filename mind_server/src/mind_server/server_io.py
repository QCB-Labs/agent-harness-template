"""The single JSONL append primitive and server clock."""
import json
import os
from datetime import datetime, timezone


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def _append_json(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('ab+') as stream:
        stream.seek(0, 2)
        if stream.tell():
            stream.seek(-1, 2)
            if stream.read(1) != b'\n':
                stream.write(b'\n')
        stream.write((json.dumps(record, ensure_ascii=False, separators=(',', ':')) + '\n').encode('utf-8'))
        stream.flush()
        os.fsync(stream.fileno())


# One owner per ledger directory, enforced across processes by WriterLock.
from weakref import WeakValueDictionary
owners = WeakValueDictionary()


def append_json(path, record):
    owner = owners.get(str(path.parent.resolve()))
    if owner is not None and getattr(owner, 'unhealthy', False):
        from .store import Refused
        raise Refused('writer_unhealthy', 'Restart after durable recovery before writing.')
    try:
        _append_json(path, record)
    except Exception:
        if owner is not None:
            owner.latch()
        raise
