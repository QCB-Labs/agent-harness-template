"""Agent-owned Ed25519 challenge sessions and per-request MCP authentication."""
import asyncio
import base64
import binascii
import hashlib
import hmac
import json
import secrets
import time
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import RLock

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from starlette.requests import Request
from starlette.responses import JSONResponse
from .integrity import atomic
from .server_io import utc_now, append_json

identity = ContextVar('mind_session_identity', default=None)
conversation = ContextVar('mind_conversation', default=None)


def decode(value, length):
    try:
        if not isinstance(value, str):
            raise ValueError()
        raw = base64.b64decode(value, validate=True)
        if len(raw) != length or base64.b64encode(raw).decode() != value:
            raise ValueError()
        return raw
    except (ValueError, binascii.Error):
        raise LoginError(400, 'bad_encoding') from None


class LoginError(ValueError):
    def __init__(self, status, code):
        self.status, self.code = status, code


def register_key(config, public_key, replace=False):
    decode(public_key, 32)
    path = Path(config.paths.install) / 'agent-key.json'
    if path.exists() and not replace:
        raise ValueError('Agent key exists; replacement requires --replace')
    replacing = path.exists()
    atomic(path, dict(agent=config.agent, algorithm='Ed25519', public_key=public_key, registered_at=utc_now()))
    if replacing:
        append_json(Path(config.paths.ledgers) / config.agent / 'audit.jsonl',
                    dict(at=utc_now(), call='register-agent-key', agent=config.agent, replaced=True))


class Sessions:
    def __init__(self, store):
        self.store = store
        self.lock = RLock()
        self.used, self.sessions, self.bindings = {}, {}, {}
        self.challenge_secret = secrets.token_bytes(32)
        self.requests, self.timers = {}, {}
        self.manager = None
        self.loop = None
        self.cleanup_tasks = set()
        self.last_refusal = float('-inf')
        self.suppressed = 0
        path = Path(store.config.paths.install) / 'server-id.json'
        if path.exists():
            self.server_id = json.loads(path.read_bytes())['server_id']
        else:
            self.server_id = secrets.token_hex(16)
            if self.writable():
                atomic(path, dict(server_id=self.server_id))

    def writable(self):
        return not self.store.integrity_failed and not getattr(self.store, 'unhealthy', False)

    def live(self, context):
        if context is None:
            return True  # Direct local calls carry no HTTP identity.
        with self.lock:
            return time.monotonic() < self.sessions.get(context['session_hash'], float('-inf'))

    def _revoke_locked(self, hashed):
        self.sessions.pop(hashed, None)
        timer = self.timers.pop(hashed, None)
        if timer:
            timer.cancel()
        tasks = self.requests.pop(hashed, set())
        transports = [key for key, (owner, _) in self.bindings.items() if owner == hashed]
        for key in transports:
            del self.bindings[key]
        # Queue cancellation outside the lock, on the owning event loop.
        if self.loop and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self._finish_revocation, tasks, transports)

    def _finish_revocation(self, tasks, transports):
        for task in tasks:
            task.cancel()
        if self.manager:
            for key in transports:
                transport = self.manager._server_instances.get(key)
                if transport is not None:
                    task = self.loop.create_task(self.manager._discard_session(key, transport))
                    self.cleanup_tasks.add(task)
                    task.add_done_callback(self.cleanup_tasks.discard)

    def expire(self, hashed):
        with self.lock:
            if time.monotonic() >= self.sessions.get(hashed, float('-inf')):
                self._revoke_locked(hashed)

    def _timer_locked(self, hashed):
        if self.loop and hashed not in self.timers:
            self.timers[hashed] = self.loop.call_later(
                max(0, self.sessions[hashed] - time.monotonic()), self.expire, hashed)

    def purge(self):
        now = time.monotonic()
        with self.lock:
            self.used = {k: v for k, v in self.used.items() if now < v}
            for hashed, deadline in list(self.sessions.items()):
                if now >= deadline:
                    self._revoke_locked(hashed)

    def audit_refusal(self, code):
        with self.lock:
            now = time.monotonic()
            if not self.writable() or now - self.last_refusal < 1:
                self.suppressed += 1
                return
            self.last_refusal = now
            try:
                self.store.audit(dict(at=utc_now(), call='authentication', failed_check=code))
            except Exception:
                # The writer owns the durable latch. A refusal always remains 401/400.
                self.suppressed += 1
                if hasattr(self.store, 'latch'):
                    self.store.latch()

    def challenge(self):
        payload = secrets.token_bytes(16) + int((time.monotonic() + 60) * 1000).to_bytes(8, 'big')
        value = base64.b64encode(payload + hmac.digest(self.challenge_secret, payload, 'sha256')).decode()
        return dict(challenge=value, server_id=self.server_id,
                    expires_at=(datetime.now(timezone.utc) + timedelta(seconds=60)).isoformat())

    def open(self, body):
        try:
            self.loop = asyncio.get_running_loop()
        except RuntimeError:
            pass
        challenge, signature = body.get('challenge'), body.get('signature')
        encoded = decode(challenge, 56)
        raw = decode(signature, 64)
        with self.lock:
            self.purge()
            if not hmac.compare_digest(encoded[24:], hmac.digest(self.challenge_secret, encoded[:24], 'sha256')):
                raise LoginError(401, 'unauthenticated')
            deadline = int.from_bytes(encoded[16:24], 'big') / 1000
            if time.monotonic() >= deadline or challenge in self.used:
                raise LoginError(401, 'unauthenticated')
            try:
                key = json.loads((Path(self.store.config.paths.install) / 'agent-key.json').read_bytes())
                if key['agent'] != self.store.config.agent or key['algorithm'] != 'Ed25519':
                    raise ValueError()
                public = Ed25519PublicKey.from_public_bytes(decode(key['public_key'], 32))
                message = f'mind-server.session.v1:{self.store.config.agent}:{self.server_id}:{challenge}'.encode()
                public.verify(raw, message)
            except (OSError, ValueError, KeyError, InvalidSignature):
                raise LoginError(401, 'unauthenticated') from None
            token = base64.b64encode(secrets.token_bytes(32)).decode()
            hashed = hashlib.sha256(token.encode()).hexdigest()
            if not self.writable():
                raise LoginError(503, 'integrity_failed' if self.store.integrity_failed else 'writer_unhealthy')
            try:
                self.store.audit(dict(at=utc_now(), call='session/open', agent=self.store.config.agent, session_hash=hashed))
            except Exception:
                if hasattr(self.store, 'latch'):
                    self.store.latch()
                raise LoginError(503, 'writer_unhealthy') from None
            self.used[challenge] = deadline
            if len(self.sessions) >= 8:
                self._revoke_locked(next(iter(self.sessions)))
            seconds = self.store.config.auth.session_seconds
            self.sessions[hashed] = time.monotonic() + seconds
            self._timer_locked(hashed)
            return dict(session=token, expires_at=(datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat())

    def authenticate(self, authorization, transport=None, handle=None, *, conversation=None):
        self.purge()
        if not authorization or not authorization.startswith('Bearer '):
            raise LoginError(401, 'unauthenticated')
        hashed = hashlib.sha256(authorization[7:].encode()).hexdigest()
        with self.lock:
            matched = next((key for key in self.sessions if hmac.compare_digest(key, hashed)), None)
            owner, bound = self.bindings.get(transport, ('', ''))
            if matched is None or (transport is not None and (not hmac.compare_digest(owner, matched)
                                    or (conversation is not None and bound != conversation))):
                raise LoginError(401, 'unauthenticated')
            if handle is not None:
                self.requests.setdefault(matched, set()).add(handle)
            self._timer_locked(matched)
            return dict(agent=self.store.config.agent, session_hash=matched), self.sessions[matched]


class AuthApp:
    def __init__(self, app, sessions):
        self.app, self.sessions = app, sessions

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        sessions = self.sessions
        sessions.loop = asyncio.get_running_loop()
        sessions.purge()
        request = Request(scope, receive)
        path = scope['path']
        try:
            if path.startswith('/session/'):
                body = bytearray()
                async for chunk in request.stream():
                    body.extend(chunk)
                    if len(body) > 4096:
                        raise LoginError(413, 'body_too_large')
                if request.method != 'POST':
                    return await JSONResponse({}, status_code=405)(scope, receive, send)
                if path == '/session/challenge':
                    result = sessions.challenge()
                elif path == '/session/open':
                    try:
                        parsed = json.loads(body)
                        if not isinstance(parsed, dict):
                            raise ValueError()
                    except ValueError:
                        raise LoginError(400, 'bad_encoding') from None
                    result = sessions.open(parsed)
                else:
                    return await JSONResponse({}, status_code=404)(scope, receive, send)
                return await JSONResponse(result)(scope, receive, send)
            if path in ('/ingest', '/wake'):
                return await self.app(scope, receive, send)
            handle = asyncio.current_task()
            registered_conversation = request.headers.get('x-mind-conversation', '')
            context, deadline = sessions.authenticate(
                request.headers.get('authorization'), request.headers.get('mcp-session-id'), handle,
                conversation=registered_conversation)
            token = identity.set(context)
            async def bound_send(message):
                if message['type'] == 'http.response.start':
                    for key, value in message.get('headers', []):
                        if key.lower() == b'mcp-session-id':
                            with sessions.lock:
                                if not sessions.live(context):
                                    raise asyncio.CancelledError()
                                sessions.bindings[value.decode()] = context['session_hash'], registered_conversation
                await send(message)
            try:
                await self.app(scope, receive, bound_send)
            except asyncio.CancelledError:
                if sessions.live(context):
                    raise
                # The response closes when revocation cancels its stream.
            finally:
                with sessions.lock:
                    sessions.requests.get(context['session_hash'], set()).discard(handle)
                identity.reset(token)
        except LoginError as error:
            if error.status in (400, 401):
                sessions.audit_refusal(error.code)
            await JSONResponse(dict(refused=True, failed_check=error.code), status_code=error.status)(scope, receive, send)
