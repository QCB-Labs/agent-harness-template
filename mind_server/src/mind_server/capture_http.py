"""Authenticated capture routes, separate from the model's MCP surface."""
import asyncio
import hashlib
import json
import secrets
from pathlib import Path
from pydantic import Field
from .config import Strict
from .integrity import atomic
from .store import Refused
from .budgets import schema_reason
from .server_io import utc_now

class Wake(Strict):
    wake: int = Field(ge=0)
    conversation: str
    client: str
    transcript: str

class Registration(Wake):
    registered_at: str | None = None


def mapping(store):
    from .store import stat_key
    path = Path(store.config.paths.state) / 'wakes.json'
    cache = getattr(store, '_file_cache', None)
    sk = stat_key(path)
    if cache is not None:
        entry = cache.get('wakes')
        if entry is not None and entry[0] == sk:
            return {k: dict(v) for k, v in entry[1].items()}
    rows = json.loads(path.read_bytes()) if path.exists() else {}
    if not isinstance(rows, dict):
        if cache is not None:
            cache.pop('wakes', None)
        raise ValueError('Wake registry must be an object.')
    try:
        registrations = [Registration.model_validate(row) for row in rows.values()]
        if (any(key != row.conversation for key, row in zip(rows, registrations))
                or len({row.wake for row in registrations}) != len(registrations)):
            raise ValueError('Wake registry contains conflicting registrations.')
    except ValueError:
        if cache is not None:
            cache.pop('wakes', None)
        raise
    if cache is not None:
        cache['wakes'] = (stat_key(path), {k: dict(v) for k, v in rows.items()})
    return rows


def resume_wake(store, rows):
    """Resume the newest open registration after validating wake metadata."""
    sealed = {row['wake'] for row in store.manifests}
    open_rows = [row for row in rows.values() if row['wake'] not in sealed]
    if open_rows:
        newest = max(open_rows, key=lambda row: row['wake'])
        store.config.session.wake = newest['wake']
        store.config.session.session = newest['conversation']


def add_key(config, name):
    if name not in config.ingest.keys:
        raise ValueError('Configure ingest.keys permissions before creating a key.')
    path = Path(config.paths.install) / 'ingest-keys.json'
    keys = json.loads(path.read_bytes()) if path.exists() else {}
    key = secrets.token_hex(32)
    keys[name] = hashlib.sha256(key.encode()).hexdigest()
    atomic(path, keys)
    return key

def authenticate(store, authorization):
    if not authorization or not authorization.startswith('Bearer '):
        return None
    digest = hashlib.sha256(authorization[7:].encode()).hexdigest()
    from .store import stat_key
    path = Path(store.config.paths.install) / 'ingest-keys.json'
    cache = getattr(store, '_file_cache', None)
    sk = stat_key(path)
    if sk is None:
        if cache is not None:
            cache.pop('ingest_keys', None)
        return None
    keys = None
    if cache is not None:
        entry = cache.get('ingest_keys')
        if entry is not None and entry[0] == sk:
            keys = entry[1]
            if keys is None:
                return None
    if keys is None:
        try:
            keys = json.loads(path.read_bytes())
        except (OSError, ValueError):
            if cache is not None:
                cache['ingest_keys'] = (sk, None)
            return None
        if not isinstance(keys, dict) or any(not isinstance(value, str) for value in keys.values()):
            if cache is not None:
                cache['ingest_keys'] = (sk, None)
            return None
        if cache is not None:
            cache['ingest_keys'] = (stat_key(path), keys)
    return next((name for name, expected in keys.items()
                 if secrets.compare_digest(digest, expected) and name in store.config.ingest.keys), None)

def register(store, key, body):
    try:
        wake = Wake.model_validate(body)
    except ValueError as error:
        raise Refused('schema', schema_reason(error)) from error
    if 'wake' not in store.config.ingest.keys[key].can:
        raise Refused('ingest_not_allowed', 'Key does not permit wake registration.')
    row = wake.model_dump()
    from .sweep import transcript_path
    try:
        transcript_path(store.config, row)
    except (OSError, ValueError, RuntimeError) as error:
        raise Refused('transcript_outside_scope', str(error)) from error
    rows = mapping(store)
    if wake.conversation in rows:
        if any(rows[wake.conversation][field] != value for field, value in row.items()):
            raise Refused('schema', 'A conversation cannot be reassigned.')
        return {'wake': wake.wake, 'conversation': wake.conversation}
    if rows:
        previous = max(rows.values(), key=lambda item: item['wake'])
        if wake.wake != previous['wake'] + 1:
            raise Refused('wake_order', 'Register the next wake only.')
        from .sealing import manifests
        sealed = {manifest['wake'] for manifest in manifests(store)}
        if any(registration['wake'] not in sealed for registration in rows.values()):
            raise Refused('wake_overlap', 'The previous wake must be sealed before registering the next wake.')
        closing = Path(store.config.paths.state) / f"closing-{previous['wake']}.json"
        if closing.exists():
            raise Refused('seal_in_progress', 'Finish the previous wake’s closing before registering the next wake.')
    elif wake.wake < store.config.session.wake:
        raise Refused('wake_order', 'Registration precedes the configured wake.')
    rows[wake.conversation] = dict(row, registered_at=utc_now())
    wakes_path = Path(store.config.paths.state) / 'wakes.json'
    atomic(wakes_path, rows)
    cache = getattr(store, '_file_cache', None)
    if cache is not None:
        from .store import stat_key
        cache['wakes'] = (stat_key(wakes_path), {k: dict(v) for k, v in rows.items()})
    if hasattr(store, '_record_aux_stat'):
        store._record_aux_stat(wakes_path)
    if (store.config.session.wake, store.config.session.session) != (wake.wake, wake.conversation):
        store.config.session.wake = wake.wake
        store.config.session.session = wake.conversation
        if hasattr(store, 'wake_check'):
            del store.wake_check
    return {'wake': wake.wake, 'conversation': wake.conversation}

def blocked(store):
    from .wake import refresh, soft
    refresh(store)
    return getattr(store, 'unhealthy', False) or store.integrity_failed or soft(store)

class BodyTooLarge(ValueError):
    pass


async def read_body(request, maximum=4 * 1024 * 1024, seconds=2):
    body = bytearray()
    async with asyncio.timeout(seconds):
        async for chunk in request.stream():
            if len(body) + len(chunk) > maximum:
                raise BodyTooLarge('Capture body exceeds its byte limit.')
            body.extend(chunk)
    return json.loads(body)


async def wait_for_capture(server, wake):
    pending = tuple(future for future, owner in server.capture_pending.items() if owner == wake)
    if pending:
        await asyncio.shield(asyncio.gather(*pending))


def install(server):
    from starlette.responses import JSONResponse as RawJSONResponse
    from .budgets import bounded
    def JSONResponse(data, **kwargs):
        return RawJSONResponse(bounded(data, server.config.limits.answer_bytes), **kwargs)
    server.capture_pending = {}

    def refusal_payload(store, path, failure, body):
        result, identifier = store.refusal(path, failure)
        store.audit(dict(at=utc_now(), call=path, input=body, output=result, landed=[], refused=[identifier]))
        return result, (403 if failure.check in ('ingest_not_allowed', 'wrong_server') else 400)

    for path in ('/ingest', '/wake'):
        def endpoint_for(path):
            async def endpoint(request):
                store = server.store
                from urllib.parse import unquote
                authorization = request.headers.get('authorization')
                capture_conversation = request.headers.get('x-mind-capture-conversation')
                if capture_conversation is not None:
                    capture_conversation = unquote(capture_conversation)

                def pre_check():
                    with store.lock:
                        key = authenticate(store, authorization)
                        if key is None:
                            return 'unauthenticated', None, None
                        if blocked(store) if path == '/wake' else not store.verify_fast():
                            return 'blocked', ('writer_unhealthy' if getattr(store, 'unhealthy', False) else 'integrity_failed'), None
                        registration = mapping(store).get(capture_conversation) if capture_conversation is not None else None
                        admitted_wake = registration['wake'] if registration else store.config.session.wake
                        return 'ok', key, admitted_wake

                state, value, admitted_wake = await asyncio.to_thread(pre_check)
                if state == 'unauthenticated':
                    await asyncio.to_thread(server.sessions.audit_refusal, 'unauthenticated')
                    return JSONResponse({'failed_check': 'unauthenticated'}, status_code=401)
                if state == 'blocked':
                    return JSONResponse({'failed_check': value}, status_code=503)
                key = value

                pending = asyncio.get_running_loop().create_future()
                if path == '/ingest':
                    server.capture_pending[pending] = admitted_wake
                try:
                    try:
                        body = await read_body(request)
                        if path == '/wake':
                            prior_wake = store.config.session.wake
                            await wait_for_capture(server, prior_wake)
                            if prior_wake != store.config.session.wake:
                                return JSONResponse({'failed_check': 'wake_changed'}, status_code=409)
                    except BodyTooLarge:
                        return JSONResponse({'failed_check': 'capture_too_large'}, status_code=413)
                    except TimeoutError:
                        return JSONResponse({'failed_check': 'capture_timeout'}, status_code=408)
                    except ValueError:
                        def invalid_json():
                            with store.lock:
                                if authenticate(store, authorization) != key:
                                    return 'unauthenticated', None, 401
                                if blocked(store) if path == '/wake' else not store.verify_fast():
                                    return 'response', {'failed_check': 'writer_unhealthy' if store.unhealthy else 'integrity_failed'}, 503
                                payload, code = refusal_payload(store, path, Refused('schema', 'Invalid JSON.'), None)
                                return 'response', payload, code
                        outcome, payload, code = await asyncio.to_thread(invalid_json)
                        if outcome == 'unauthenticated':
                            await asyncio.to_thread(server.sessions.audit_refusal, 'unauthenticated')
                            return JSONResponse({'failed_check': 'unauthenticated'}, status_code=401)
                        return JSONResponse(payload, status_code=code)

                    def process_body():
                        with store.lock:
                            if authenticate(store, authorization) != key:
                                return 'unauthenticated', None, 401
                            if blocked(store) if path == '/wake' else not store.verify_fast():
                                return 'response', {'failed_check': 'writer_unhealthy' if store.unhealthy else 'integrity_failed'}, 503
                            if not isinstance(body, dict) or 'key' in body:
                                payload, code = refusal_payload(store, path, Refused('schema', 'Expected an object without key.'), None)
                                return 'response', payload, code
                            target = body.pop('server_id', None)
                            if target != server.sessions.server_id:
                                payload, code = refusal_payload(store, path, Refused('wrong_server', 'Capture requires this installation server_id.'), None)
                                return 'response', payload, code
                            if path == '/ingest':
                                event = body.get('event')
                                if capture_conversation is not None and (
                                        not isinstance(event, dict) or event.get('conversation') != capture_conversation):
                                    payload, code = refusal_payload(store, path, Refused('wrong_conversation', 'Capture conversation does not match.'), None)
                                    return 'response', payload, code
                                from .observations import ingest
                                try:
                                    with store.verified_capture():
                                        result = ingest(store, key=key, **body)
                                except TypeError:
                                    payload, code = refusal_payload(store, path, Refused('schema', 'Unexpected or missing fields.'), body)
                                    return 'response', payload, code
                                except Refused as error:
                                    result = error.response
                                    return 'response', result, (403 if error.check in ('ingest_not_allowed', 'no_self_capture') else 400)
                                return 'response', result, 200
                            try:
                                result = register(store, key, body)
                            except Refused as error:
                                payload, code = refusal_payload(store, path, error, body)
                                return 'response', payload, code
                            store.audit(dict(at=utc_now(), call=path, input=body, output=result, landed=[], refused=[]))
                            return 'response', result, 200

                    outcome, payload, code = await asyncio.to_thread(process_body)
                    if outcome == 'unauthenticated':
                        await asyncio.to_thread(server.sessions.audit_refusal, 'unauthenticated')
                        return JSONResponse({'failed_check': 'unauthenticated'}, status_code=401)
                    return JSONResponse(payload, status_code=code)
                except OSError:
                    if getattr(store, 'unhealthy', False):
                        return JSONResponse({'failed_check':'writer_unhealthy'}, status_code=503)
                    raise
                finally:
                    server.capture_pending.pop(pending, None)
                    if not pending.done():
                        pending.set_result(None)
            return endpoint
        server.custom_route(path, methods=['POST'])(endpoint_for(path))
