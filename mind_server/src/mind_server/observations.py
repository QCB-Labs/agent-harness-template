"""Observation ingress; the adapter-facing function is not an MCP tool."""
import hashlib
import os
from typing import Annotated

from pydantic import Field
from .config import Strict, Domain
from .server_io import utc_now
from .store import Refused


class BytesRef(Strict):
    sha256: Annotated[str, Field(pattern=r'^[0-9a-f]{64}$')]


def ingest(store, *, channel, source, raw=None, bytes_ref=None, domain=None, event=None):
    config = store.config
    if not config.layers.L1:
        raise Refused('layer_disabled', 'Observation writes are disabled.', 'Ask the operator to enable observation writes.')
    if (raw is None) == (bytes_ref is None):
        raise Refused('content_choice', 'Supply exactly one of raw and bytes_ref.')
    entry = config.channels.get(channel)
    domains = domain if domain is not None else (entry.domain if entry else ['system'])
    if not isinstance(domains, list) or any(item not in Domain.__args__ for item in domains):
        raise Refused('schema', 'Invalid domain list.')
    if raw is not None:
        if not isinstance(raw, str):
            raise Refused('schema', 'raw must be a string.')
        data = raw.encode('utf-8')
        if len(data) <= config.limits.max_inline_bytes:
            content = {'raw': raw}
        else:
            digest = hashlib.sha256(data).hexdigest()
            path = store.resolve_blob('blobs/' + digest)
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                with path.open('xb') as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
            except FileExistsError:
                if path.read_bytes() != data:
                    raise Refused('invalid_blob', 'Existing blob has different bytes.')
            content = {'bytes_ref': {'sha256': digest, 'path': 'blobs/' + digest}}
    else:
        try:
            ref = BytesRef.model_validate(bytes_ref) if not isinstance(bytes_ref, BytesRef) else bytes_ref
        except ValueError as error:
            raise Refused('schema', 'bytes_ref requires a lowercase SHA-256 digest.') from error
        path = store.resolve_blob('blobs/' + ref.sha256)
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != ref.sha256:
            raise Refused('invalid_blob', 'Blob must exist and match its SHA-256 digest.')
        content = {'bytes_ref': {'sha256': ref.sha256, 'path': 'blobs/' + ref.sha256}}
    fields = {'kind': 'observation', 'at': utc_now(), 'author': config.session.model_dump(),
              'domain': domains, 'derived_from': [],
              'provenance': {'type': 'direct_observation', 'channel': channel, 'source': source},
              'authority': {'instruction': False, 'factual_evidence': True},
              'external_origin': not entry.own if entry else True, 'lifecycle': 'active',
              'content': content, 'event': event}
    with store.lock:
        record = store.record({}, fields=fields)
    return {'id': record['id'], 'at': record['at']}
