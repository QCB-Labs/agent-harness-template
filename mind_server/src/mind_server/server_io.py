"""The single JSONL append primitive and server clock."""
import json
import os
from datetime import datetime, timezone


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def append_json(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('ab') as stream:
        stream.write((json.dumps(record, ensure_ascii=False, separators=(',', ':')) + '\n').encode('utf-8'))
        stream.flush()
        os.fsync(stream.fileno())
