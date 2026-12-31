"""Observation ingress; the adapter-facing function is not an MCP tool."""
import hashlib
import os
from typing import Annotated

from pydantic import Field
from .config import Strict, Domain
from .budgets import schema_reason
from .server_io import utc_now
from .store import Refused


class BytesRef(Strict):
    sha256: Annotated[str, Field(pattern=r'^[0-9a-f]{64}$')]


def _ingest(store, *, key, channel, source, event, status, route, raw=None, bytes_ref=None, cards=None, step=None, args=None):
    from .ingress import Request
    try:
        request = Request.model_validate(dict(key=key, channel=channel, source=source, event=event,
                                             status=status, route=route, cards=cards, step=step))
    except ValueError as error:
        raise Refused('schema', schema_reason(error)) from error
    source = request.source.model_dump(exclude_none=True)
    if channel.startswith('subagent:'):
        source['kind'] = 'subagent'
    if channel.startswith('tool:mind.'):
        raise Refused('no_self_capture', 'Mind calls are never captured.')
    allowed = store.config.ingest.keys.get(key)
    if allowed is None or channel not in allowed.channels or source['kind'] not in allowed.source_kinds:
        raise Refused('ingest_not_allowed', 'Key does not permit this channel and source kind.')
    from .capture import capture
    return capture(store, channel=channel, source=source, raw=raw, bytes_ref=bytes_ref, event=event, status=status, route=route, cards=cards, step=step)



def _write_observation(store, *, channel, source, raw=None, bytes_ref=None, domain=None,
                      event=None, status='delivered', route='model', cards=None, capture_fields=None):
    if not getattr(store, 'starting', False):
        store.guard()
    config = store.config
    if not config.layers.L1:
        raise Refused('layer_disabled', 'Observation writes are disabled.', 'Ask the operator to enable observation writes.')
    if status != "missing_result" and (raw is None) == (bytes_ref is None):
        raise Refused('content_choice', 'Supply exactly one of raw and bytes_ref.')
    entry = config.channels.get(channel)
    memory = channel.startswith('tool:') and channel[5:] in config.memory_tools
    domains = domain if domain is not None else (entry.domain if entry else ['system'])
    if not isinstance(domains, list) or any(item not in Domain.__args__ for item in domains):
        raise Refused('schema', 'Invalid domain list.')
    if status == "missing_result":
        content = {"missing": True}
    elif raw is not None:
        if not isinstance(raw, str):
            raise Refused('schema', 'raw must be a string.')
        data = raw.encode('utf-8')
        if len(data) <= config.limits.max_inline_bytes:
            content = {'raw': raw}
        else:
            digest = hashlib.sha256(data).hexdigest()
            path = store.resolve_blob('blobs/' + digest)
            publish_blob(store, path, data)
            from .wake import own_auxiliary_write
            own_auxiliary_write(store, 'blobs')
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
    if cards is not None and status != 'missing_result':
        content['cards'] = cards
    provenance_type = 'subagent_report' if channel.startswith('subagent:') else 'direct_observation'
    fields = {'kind': 'observation', 'at': utc_now(), 'author': config.session.model_dump(),
              'domain': domains, 'derived_from': [],
              'provenance': {'type': provenance_type, 'channel': channel, 'source': source},
              'authority': {'instruction': False, 'factual_evidence': True},
              'external_origin': True if memory else (not entry.own if entry else True), 'lifecycle': 'active',
              'content': content, 'event': event, 'status': status, 'route': route,
              'carried_types': [provenance_type]}
    with store.lock:
        fields.update(capture_fields or {})
        record = store.record({}, fields=fields)
    return {'id': record['id'], 'at': record['at']}


def _before_statuses(store, event, route=None, step=None):
    from .capture import event_index, key as event_key
    if not isinstance(event, dict) or not {'client', 'conversation', 'call', 'part'} <= event.keys():
        return {}
    try:
        k = event_key(event)
        index = event_index(store)
        candidates = list(index.get(k, ()))
        if route == 'hook' and step is not None:
            fallback_key = (event['client'], event['conversation'], 'step-' + str(step), event['part'])
            candidates.extend(index.get(fallback_key, ()))
    except TypeError:
        return {}
    return {row['id']: row['status'] for row in candidates}


def ingest(store, *, key, channel, source, event, status, route, raw=None, bytes_ref=None, cards=None, step=None, args=None):
    with store.lock:
        if getattr(store, 'unhealthy', False):
            raise Refused('writer_unhealthy', 'Restart after durable recovery before writing.')
        from .capture_http import blocked
        if blocked(store):
            raise Refused('integrity_failed', 'Repair integrity findings first.')
        input_body = dict(channel=channel, source=source, event=event, status=status, route=route, raw=raw, bytes_ref=bytes_ref, cards=cards, step=step, args=args)
        before = _before_statuses(store, event, route=route, step=step)
        try:
            result, landed = _ingest(store, key=key, channel=channel, source=source, event=event, status=status, route=route, raw=raw, bytes_ref=bytes_ref, cards=cards, step=step)
        except Refused as error:
            output, identifier = store.refusal('/ingest', error)
            if error.check == 'refused_transition':
                output = dict(id=error.observation_id, outcome='refused_transition')
            error.response = output
            store.audit(dict(at=utc_now(), call='/ingest', input=input_body, output=output, landed=[], refused=[identifier]))
            raise
        audit_capture(store, event, result, landed, before, input_body)
        return result


def trusted_ingest(store, *, recovery=False, **body):
    from .capture import capture
    from .ingress import Request
    Request.model_validate(dict(key='sweep', **{k: body[k] for k in ('channel','source','event','status','route')}, cards=body.get('cards')))
    with store.lock:
        before = _before_statuses(store, body['event'], route=body.get('route'), step=body.get('step'))
        result, landed = capture(store, recovery=recovery,
                                 **{k: body.get(k) for k in ('channel','source','event','status','route','raw','bytes_ref','cards','step')})
        audit_capture(store, body['event'], result, landed, before, body, trusted_replay=recovery)
        return result


def audit_capture(store, event, result, landed, before, input_body, *, trusted_replay=False):
    from .capture_http import mapping
    from .sealing import manifests
    registered = mapping(store).get(event['conversation'])
    late = bool(registered and any(m['wake'] == registered['wake'] for m in manifests(store)))
    store.audit(dict(at=utc_now(), call='/ingest', input=input_body, output=result, landed=landed,
                     refused=[], late=late, trusted_replay=trusted_replay,
                     late_confirmation=result['outcome']=='status' and before.get(result['id'])=='unconfirmed'))


def publish_blob(store, path, data):
    """Publish a fully synced inode exclusively; preserve corrupt final files."""
    import tempfile
    import secrets
    from pathlib import Path
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        with store.lock:
            while True:
                try:
                    os.link(temporary, path)
                    break
                except FileExistsError:
                    if hashlib.sha256(path.read_bytes()).hexdigest() == path.name:
                        break
                    archive = Path(store.config.paths.state) / 'torn-blobs'
                    archive.mkdir(parents=True, exist_ok=True)
                    target = archive / (path.name + '-' + utc_now().replace(':','-') + '-' + secrets.token_hex(8) + '.bin')
                    # Exclusive link preserves every old fragment before unlinking.
                    os.link(path, target)
                    path.unlink()
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def write_observation(store, **kwargs):
    with store.lock:
        return _write_observation(store, **kwargs)
