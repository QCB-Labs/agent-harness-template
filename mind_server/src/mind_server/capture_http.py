"""Authenticated capture routes, separate from the model's MCP surface."""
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

def mapping(store):
    path = Path(store.config.paths.state) / 'wakes.json'
    return json.loads(path.read_bytes()) if path.exists() else {}

def resume_wake(config):
    """At start, follow the newest registered wake that has not been sealed (brief 77 fix 2).

    The configured wake is only a default: a long-lived adapter may start this server
    with the wake it read hours earlier, and a conversation already registered is never
    registered again. Sealed wakes are those with a manifest.
    """
    from .state import ledger_rows
    path = Path(config.paths.state) / 'wakes.json'
    rows = json.loads(path.read_bytes()) if path.exists() else {}
    try:
        sealed = {row.get('wake') for row in ledger_rows(Path(config.paths.ledgers) / config.agent / 'manifests.jsonl')}
    except (OSError, ValueError):
        sealed = set()
    open_rows = [row for row in rows.values() if isinstance(row.get('wake'), int) and row['wake'] not in sealed]
    if open_rows:
        newest = max(open_rows, key=lambda row: row['wake'])
        if newest['wake'] > config.session.wake:
            config.session.wake = newest['wake']
            config.session.session = newest['conversation']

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
    path = Path(store.config.paths.install) / 'ingest-keys.json'
    try:
        keys = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return None
    if not isinstance(keys, dict) or any(not isinstance(value, str) for value in keys.values()):
        return None
    return next((name for name, expected in keys.items()
                 if secrets.compare_digest(digest, expected) and name in store.config.ingest.keys), None)

def register(store, key, body):
    try:
        wake = Wake.model_validate(body)
    except ValueError as error:
        raise Refused('schema', schema_reason(error)) from error
    if 'wake' not in store.config.ingest.keys[key].can:
        raise Refused('ingest_not_allowed', 'Key does not permit wake registration.')
    rows = mapping(store)
    row = wake.model_dump()
    if wake.conversation in rows and rows[wake.conversation] != row:
        raise Refused('schema', 'A conversation cannot be reassigned.')
    rows[wake.conversation] = row
    atomic(Path(store.config.paths.state) / 'wakes.json', rows)
    if wake.wake >= store.config.session.wake and (store.config.session.wake != wake.wake or store.config.session.session != wake.conversation):
        store.config.session.wake = wake.wake
        store.config.session.session = wake.conversation
        if hasattr(store, 'wake_check'):
            del store.wake_check
    return {'wake': wake.wake, 'conversation': wake.conversation}

def blocked(store):
    from .wake import refresh, soft
    refresh(store)
    return getattr(store, 'unhealthy', False) or store.integrity_failed or soft(store)

def install(server):
    import asyncio
    from starlette.responses import JSONResponse as RawJSONResponse
    from .budgets import bounded
    def JSONResponse(data, **kwargs):
        return RawJSONResponse(bounded(data, server.config.limits.answer_bytes), **kwargs)
    server.capture_pending = set()

    def refusal(store, path, failure, body):
        result, identifier = store.refusal(path, failure)
        store.audit(dict(at=utc_now(), call=path, input=body, output=result, landed=[], refused=[identifier]))
        return JSONResponse(result, status_code=403 if failure.check in ('ingest_not_allowed', 'wrong_server') else 400)

    for path in ('/ingest', '/wake'):
        def endpoint_for(path):
            async def endpoint(request):
                store = server.store
                with store.lock:
                    key = authenticate(store, request.headers.get('authorization'))
                    if key is None:
                        server.sessions.audit_refusal('unauthenticated')
                        return JSONResponse({'failed_check': 'unauthenticated'}, status_code=401)
                    if blocked(store):
                        return JSONResponse({'failed_check':'writer_unhealthy' if getattr(store,'unhealthy',False) else 'integrity_failed'}, status_code=503)
                pending = asyncio.get_running_loop().create_future()
                server.capture_pending.add(pending)
                try:
                    try:
                        body = await request.json()
                    except ValueError:
                        with store.lock:
                            if authenticate(store, request.headers.get('authorization')) != key:
                                server.sessions.audit_refusal('unauthenticated')
                                return JSONResponse({'failed_check':'unauthenticated'}, status_code=401)
                            if blocked(store):
                                return JSONResponse({'failed_check':'writer_unhealthy' if store.unhealthy else 'integrity_failed'}, status_code=503)
                            return refusal(store, path, Refused('schema', 'Invalid JSON.'), None)
                    with store.lock:
                        if authenticate(store, request.headers.get('authorization')) != key:
                            server.sessions.audit_refusal('unauthenticated')
                            return JSONResponse({'failed_check': 'unauthenticated'}, status_code=401)
                        if blocked(store):
                            return JSONResponse({'failed_check': 'writer_unhealthy' if store.unhealthy else 'integrity_failed'}, status_code=503)
                        if not isinstance(body, dict) or 'key' in body:
                            return refusal(store, path, Refused('schema', 'Expected an object without key.'), None)
                        target = body.pop('server_id', None)
                        if target != server.sessions.server_id:
                            return refusal(store, path, Refused('wrong_server', 'Capture requires this installation server_id.'), None)
                        if path == '/ingest':
                            from .observations import ingest
                            try:
                                result = ingest(store, key=key, **body)
                            except TypeError:
                                return refusal(store, path, Refused('schema', 'Unexpected or missing fields.'), body)
                            except Refused as error:
                                result = error.response
                                return JSONResponse(result, status_code=403 if error.check in ('ingest_not_allowed', 'no_self_capture') else 400)
                            return JSONResponse(result)
                        try:
                            result = register(store, key, body)
                        except Refused as error:
                            return refusal(store, path, error, body)
                        store.audit(dict(at=utc_now(), call=path, input=body, output=result, landed=[], refused=[]))
                        return JSONResponse(result)
                except OSError:
                    if getattr(store, 'unhealthy', False):
                        return JSONResponse({'failed_check':'writer_unhealthy'}, status_code=503)
                    raise
                finally:
                    server.capture_pending.discard(pending)
                    if not pending.done():
                        pending.set_result(None)
            return endpoint
        server.custom_route(path, methods=['POST'])(endpoint_for(path))
