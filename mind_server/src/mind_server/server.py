"""Loopback MCP interface. Operator state is never exposed as a resource."""
import asyncio
import json
from typing import Literal
from pathlib import Path

from jsonschema import validate, ValidationError
from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult, TextContent
from .budgets import schema_reason
from .server_io import utc_now
from .store import Store, Refused
from .observations import write_observation, BytesRef
from .queries import inspect, recent_observations
from .config import Domain
from .proposals import propose, Kind, all_records


def check_session_manager(manager):
    """Revocation (brief 74 fix 3) uses two private parts of mcp's session manager.
    Refuse to serve HTTP without them, so an mcp upgrade can't silently leave an
    ended session's transports running."""
    import inspect as _inspect
    if not isinstance(getattr(manager, '_server_instances', None), dict) or \
            not _inspect.iscoroutinefunction(getattr(manager, '_discard_session', None)):
        raise RuntimeError('This mcp version lacks StreamableHTTPSessionManager._server_instances '
                           'or ._discard_session, which session revocation needs; '
                           'update mind_server/auth.py for it before serving.')


class MindServer(FastMCP):
    def __init__(self, config):
        self.config = config
        self.store = Store(config, resume=True)
        try:
            self.store.durability_barrier()
            from .state import recover
            from .wake import registration_findings, soft
            from .sealing import closing_plans, resume_closings
            plans, findings = closing_plans(self.store)
            if not self.store.integrity_failed:
                findings.extend(registration_findings(self.store, self.store.manifests))
            if findings:
                from .integrity import state_file
                self.store.integrity_findings.extend(findings)
                self.store.integrity_failed = True
                state_file(self.store, 'integrity', dict(findings=self.store.integrity_findings, passed=False))
            if not self.store.integrity_failed and not soft(self.store):
                recover(self.store)
                resume_closings(self.store, plans)
        except BaseException:
            self.store.close()
            raise
        self.audit_path = Path(config.paths.ledgers) / config.agent / 'audit.jsonl'
        super().__init__('mind-server', host=config.bind.host, port=config.bind.port)
        if not self.store.integrity_failed and not self.store.unhealthy:
            self.store.audit({'at': utc_now(), 'startup': config.layers.model_dump()})
            if not self.store.integrity_findings:
                self.store.record_file_stats()
        from .wake import snapshot
        self.store.post_startup_snapshot = snapshot(self.store)
        from .capture_http import install
        install(self)
        from .auth import Sessions
        self.sessions = Sessions(self.store)
        self.tool()(self.seal)
        self.tool()(self.whoami)
        self.tool()(self.observe)
        self.tool()(self.propose)
        self.tool()(self.inspect)
        self.tool(name='link')(self.link)
        self.tool()(self.associate)
        self.tool()(self.recall)
        self.tool()(self.read_blob)
        self.tool()(self.recent_observations)
        self.tool()(self.resolve)
        self.tool()(self.thread_close)
        self.tool()(self.commitment_close)
        self.resource('mind://manifest')(self._manifest_text)
        self.resource('mind://foundation')(self._foundation_text)
        self.resource('mind://threads/open')(self._threads_text)
        self.resource('mind://commitments/open')(self._commitments_text)
        self._mcp_server.call_tool(validate_input=False)(self._transport_call)

    def streamable_http_app(self):
        from .auth import AuthApp
        app = super().streamable_http_app()
        check_session_manager(self.session_manager)
        self.sessions.manager = self.session_manager
        return AuthApp(app, self.sessions)

    async def list_tools(self):
        tools = await super().list_tools()
        for tool in tools:
            from copy import deepcopy
            tool.inputSchema = deepcopy(tool.inputSchema)
            tool.inputSchema['additionalProperties'] = False
            if tool.name == 'link' and 'source' in tool.inputSchema['properties']:
                tool.inputSchema['properties']['from'] = tool.inputSchema['properties'].pop('source')
                tool.inputSchema['required'] = ['from' if k == 'source' else k for k in tool.inputSchema['required']]
            if tool.name == 'propose':
                tool.inputSchema['allOf'] = [
                    {'if': {'properties': {'kind': {'const': kind}}},
                     'then': {'properties': {'record': {'properties': {
                         'content': {'type': 'object', 'properties': {
                             key: {'type': 'string'} for key in keys}}}}}}}
                    for kind, keys in [('thread', ['question', 'closes_when', 'default_if_untouched']),
                                       ('commitment', ['to', 'what', 'by', 'evidence_of_done'])]]
            if tool.name == 'recent_observations':
                tool.outputSchema = None
            for property_schema in tool.inputSchema.get('properties', {}).values():
                if 'anyOf' in property_schema:
                    property_schema['anyOf'] = [option for option in property_schema['anyOf'] if option.get('type') != 'null']
                    property_schema.pop('default', None)
        return tools

    def _request_conversation(self):
        try:
            request = self._mcp_server.request_context.request
        except LookupError:
            return None
        from urllib.parse import unquote
        return unquote(request.headers.get('x-mind-conversation', '')) if request is not None else None

    def _check_resource_conversation(self, bound=None):
        if bound is None:
            bound = self._request_conversation()
        if bound is not None and not self.store.integrity_failed:
            with self.store.lock:
                from .capture_http import mapping
                from .sealing import manifests
                registrations = mapping(self.store)
                session = self.config.session
                if registrations and (bound != session.session or bound not in registrations
                                      or any(m['wake'] == session.wake for m in manifests(self.store))):
                    raise ValueError('Resource request does not belong to the current conversation.')

    async def _transport_call(self, name, arguments):
        from .auth import conversation
        binding = conversation.set(self._request_conversation())
        try:
            result = await self.call_tool(name, arguments)
        finally:
            conversation.reset(binding)
        from .budgets import serialize
        return CallToolResult(content=[TextContent(type='text', text=serialize(result))],
                              structuredContent=result if isinstance(result, dict) else None,
                              # Only a revoked session's refusal is an MCP error; ordinary refusals are results (T4).
                              isError=bool(isinstance(result, dict) and result.get('refused')
                                           and result.get('failed_check') == 'unauthenticated'))

    def seal(self, keep: list[dict], learned: str, not_owed: str,
             checked: str | None = None, emergency: bool = False) -> dict:
        """Seal after capture drains. keep entries have {"kind":"thread" or "episode", "record":...}.
        A thread record needs domain, derived_from, provenance and content with question,
        closes_when and default_if_untouched; an episode content has text and cites percepts.
        mind.seal(keep=[], learned="Learned from this wake", not_owed="NONE", checked="Reviewed open commitments")
        NONE requires a nonempty checked description.
        """
        from .sealing import seal
        return seal(self.store, keep, learned, not_owed, checked, emergency)

    def observe(self, raw: str | None = None, bytes_ref: BytesRef | None = None,
                domain: list[str] | None = None) -> dict:
        return write_observation(self.store, channel='model_report', source={'kind': 'unknown', 'id': self.config.session.session},
                      raw=raw, bytes_ref=bytes_ref, domain=domain)

    def propose(self, kind: Kind, record: dict) -> dict:
        """Record a percept citing observations, then a belief citing percepts.
        domain is one or more of the domains whoami lists (a set: several may apply).
        mind.propose(kind="percept", record={"domain":["world"], "derived_from":["<observation id>"], "provenance":{"type":"interpretation", "source":{"kind":"self"}}, "content":{"reading":"What I take it to say"}})
        mind.propose(kind="belief", record={"domain":["world"], "derived_from":["<percept id>"], "provenance":{"type":"inference", "source":{"kind":"self"}}, "content":{"statement":"What follows"}})
        For absence, first recall the exact query; use its returned null_token and scope:
        mind.propose(kind="belief", record={"domain":["world"], "derived_from":[], "claim_type":"absence", "null_token":"<returned null_token>", "provenance":{"type":"inference", "source":{"kind":"self"}}, "content":{"statement":"No match in the named search", "space":{"ledgers":["observations"], "kinds":None, "since":None, "include_superseded":False}}})
        """
        if self.config.capture.sweeper != 'none':
            from .capture import observation_records
            from .sweep import sweep
            with self.store.lock:
                records = observation_records(self.store)
                conversations = set()
                citations = record.get('derived_from', [])
                for citation in citations if isinstance(citations, list) else []:
                    identifier = citation.get('id') if isinstance(citation, dict) else citation
                    row = records.get(identifier) if isinstance(identifier, str) else None
                    if row and row['status'] == 'generated':
                        conversations.add(row['event']['conversation'])
                for conversation in conversations:
                    sweep(self.store, self.config.session.wake, conversation_only=conversation)
        return propose(self.store, kind, record)

    def link(self, source: str, to: str, reason: str, type: object = None) -> dict:
        from .associations import link
        return link(self.store, source, to, type, reason)

    def associate(self, id: str, rels: list[str] | None = None, depth: int = 2) -> dict:
        """Follow typed links, ranked by strength then recency (no accessibility)."""
        from .associations import associate
        return associate(self.store, id, rels, depth)

    def inspect(self, id: str, depth: int = 1) -> dict:
        return inspect(self.store, id, depth)

    def recall(self, query: str, ledgers: list[str] | None = None,
               kinds: list[str] | None = None, since: str | None = None,
               include_superseded: bool = False, limit: int | None = None) -> dict:
        from .recall import recall
        return recall(self.store, query, ledgers, kinds, since, include_superseded, limit)

    def read_blob(self, observation_id: str, offset: int = 0, length: int | None = None) -> dict:
        from .blobs import read_blob
        return read_blob(self.store, observation_id, offset, length)

    def recent_observations(self, limit: int = 20) -> dict:
        if self.config.capture.sweeper != 'none':
            from .sweep import sweep
            sweep(self.store, self.config.session.wake)
        return recent_observations(self.store, limit)

    def whoami(self) -> dict:
        result = {'agent': self.config.agent, 'session': self.config.session.session,
                  'wake': self.config.session.wake, 'clock': utc_now()}
        from .wake import check
        if self.store.unhealthy:
            checked = dict(findings=self.store.integrity_findings, passed=False)
        else:
            checked = check(self.store)
        result.update(findings=checked['findings'], passed=checked['passed'])
        result['writer_healthy'] = not self.store.unhealthy
        result['auth_refusals_suppressed'] = self.sessions.suppressed
        result['server_id'] = self.sessions.server_id
        result['domains'] = list(self.config.domains)
        return result

    def resolve(self, winner: str, loser: str, reason: str) -> dict:
        from .events import resolve
        return resolve(self.store, winner, loser, reason)

    def thread_close(self, id: str, how: Literal['answered', 'defaulted', 'dropped'], note: str | None = None) -> dict:
        from .events import close
        return close(self.store, 'thread', id, how, **({'note': note} if note is not None else {}))

    def commitment_close(self, id: str, how: Literal['done', 'released', 'broken'], evidence: list[str] | None = None) -> dict:
        from .events import close
        return close(self.store, 'commitment', id, how, **({'evidence': evidence} if evidence is not None else {}))

    def open_threads(self) -> dict:
        from .resources import open_records
        return self._open_resource('thread')

    def open_commitments(self) -> dict:
        from .resources import open_records
        return self._open_resource('commitment')

    def manifest(self) -> dict:
        from .sealing import manifests
        def reader():
            rows = manifests(self.store)
            return dict(manifest=rows[-1] if rows else None, check=getattr(self.store, 'wake_check', None))
        return self._integrity_resource('mind://manifest', reader)

    async def _manifest_text(self) -> str:
        bound = self._request_conversation()
        def run():
            self._check_resource_conversation(bound)
            from .budgets import serialize
            return serialize(self.manifest())
        return await asyncio.to_thread(run)

    def foundation(self) -> dict:
        from .foundation import view
        return self._integrity_resource('mind://foundation', lambda: view(self.store))

    async def _foundation_text(self) -> str:
        bound = self._request_conversation()
        def run():
            self._check_resource_conversation(bound)
            from .budgets import serialize
            return serialize(self.foundation())
        return await asyncio.to_thread(run)

    def _integrity_resource(self, name, reader):
        from .wake import refresh
        with self.store.lock:
            refresh(self.store)
        if self.store.unhealthy:
            return dict(refused=True, failed_check='writer_unhealthy')
        if self.store.integrity_failed:
            return dict(refused=True, failed_check='integrity_failed')
        from .wake_budget import read_budget, write_budget, spent
        from .budgets import measure
        refused = []
        with self.store.lock:
            try:
                data = read_budget(self.store)
                remaining = self.config.limits.wake_bytes - data['bytes_spent']
                result = measure(reader(), remaining, None)
                if result['bytes'] > min(self.config.limits.answer_bytes, remaining):
                    raise spent(self.store, data)
                write_budget(self.store, dict(data, bytes_spent=data['bytes_spent'] + result['bytes']))
            except Refused as error:
                result, identifier = self.store.refusal(name, error)
                refused.append(identifier)
            self.store.audit(dict(at=utc_now(), call=name, input={}, output=result, landed=[], refused=refused))
        from .budgets import bounded
        return bounded(result, self.config.limits.answer_bytes)

    async def _threads_text(self) -> str:
        bound = self._request_conversation()
        def run():
            self._check_resource_conversation(bound)
            from .budgets import serialize
            return serialize(self.open_threads())
        return await asyncio.to_thread(run)

    async def _commitments_text(self) -> str:
        bound = self._request_conversation()
        def run():
            self._check_resource_conversation(bound)
            from .budgets import serialize
            return serialize(self.open_commitments())
        return await asyncio.to_thread(run)

    def _open_resource(self, kind):
        from .wake import refresh
        with self.store.lock:
            refresh(self.store)
        if self.store.unhealthy:
            return dict(refused=True, failed_check='writer_unhealthy')
        if self.store.integrity_failed:
            return dict(refused=True, failed_check='integrity_failed')
        from .resources import open_records
        name = f'mind://{kind}s/open'
        refused = []
        try:
            result = open_records(self.store, kind)
        except Refused as error:
            from .wake import soft
            if soft(self.store):
                result = dict(refused=True, failed_check=error.check, reason=error.reason)
            else:
                result, identifier = self.store.refusal(name, error)
                refused.append(identifier)
        self.store.audit(dict(at=utc_now(), call=name, input={}, output=result, landed=[], refused=refused))
        from .budgets import bounded
        return bounded(result, self.config.limits.answer_bytes)

    async def call_tool(self, name, arguments):
        from .budgets import bounded
        return bounded(await self._call_tool(name, arguments), self.config.limits.answer_bytes)

    async def _call_tool(self, name, arguments):
        from .auth import identity, conversation
        caller = identity.get()
        bound = conversation.get()
        current = self.config.session.session
        wake = self.config.session.wake
        def wrong_conversation():
            if bound is None or self.store.integrity_failed:
                return False
            with self.store.lock:
                from .capture_http import mapping
                from .sealing import manifests
                registrations = mapping(self.store)
                return bool(registrations) and (
                    bound != current or current not in registrations
                    or (name != 'seal' and any(m['wake'] == wake for m in manifests(self.store))))
        def sealed():
            with self.store.lock:
                from .sealing import manifests
                return (bound is not None and bound == current and name != 'seal'
                        and any(m['wake'] == wake for m in manifests(self.store)))
        def pre_conversation_check():
            if wrong_conversation():
                if sealed():  # rehearsal 3: the right conversation, after its seal
                    return dict(refused=True, failed_check='wake_sealed',
                                reason='This wake is sealed; a new wake starts in a new conversation.')
                return dict(refused=True, failed_check='wrong_conversation')
            return None
        pre_error = await asyncio.to_thread(pre_conversation_check)
        if pre_error is not None:
            return pre_error
        if not self.sessions.live(caller):
            return dict(refused=True, failed_check='unauthenticated')
        if name in ('seal', 'whoami'):
            from .capture_http import wait_for_capture
            await wait_for_capture(self, wake)
        tools = {tool.name: tool for tool in await self.list_tools()}

        def execute_sync():
            # No await from this check through the synchronous write and its audit.
            if bound is not None and ((wake, current) != (self.config.session.wake, self.config.session.session)
                                      or wrong_conversation()):
                return dict(refused=True, failed_check='wrong_conversation')
            if not self.sessions.live(caller):
                return dict(refused=True, failed_check='unauthenticated')
            if self.store.unhealthy:
                if name == 'whoami':
                    return self.whoami()
                return dict(refused=True, failed_check='writer_unhealthy', reason='Restart after durable recovery before writing.')
            from .wake import refresh, soft
            if name in ('seal', 'read_blob'):
                with self.store.lock:
                    refresh(self.store)
            elif name != 'whoami':
                self.store.verify_fast()
            if self.store.integrity_failed:
                if name == 'whoami':
                    return self.whoami()
                return dict(refused=True, failed_check='integrity_failed',
                            reason='Ledger parsing failed; operator repair required.',
                            what_would_pass='Repair or restore the ledgers and restart.')
            if soft(self.store) and name in ('observe','propose','link','resolve','thread_close','commitment_close','seal'):
                result = dict(refused=True, failed_check='integrity_failed', reason='Repair integrity findings first.')
                self.store.audit(dict(at=utc_now(), call=name, input=arguments, output=result, landed=[], refused=[]))
                return result
            landed, refused = [], []
            try:
                if name not in tools:
                    raise Refused('unknown_tool', 'This tool is not available.')
                if name in ('propose', 'resolve', 'thread_close', 'commitment_close', 'link') and not self.config.layers.L2:
                    raise Refused('layer_disabled', 'L2 writes are disabled.')
                schema = dict(tools[name].inputSchema, additionalProperties=False)
                validate(arguments, schema)
                if name == 'link':
                    from .associations import link
                    result = link(self.store, arguments['from'], arguments['to'], arguments.get('type'), arguments['reason'])
                elif name == 'seal':
                    from .sealing import seal
                    result = seal(self.store, **arguments, landed=landed)
                elif name == 'whoami':
                    with self.store.lock:
                        result = self.whoami()
                        landed.extend(getattr(self.store, 'check_landed', []))
                        self.store.check_landed = []
                elif name == 'propose':
                    result = self.propose(**arguments)
                else:
                    result = getattr(self, name)(**arguments)
                if name == 'recall' and 'null_token' in result:
                    with self.store.lock:
                        landed.append(self.store.issued_tokens[result['null_token']]['id'])
                if name == 'link' and not result.get('duplicate'):
                    landed.append(result['id'])
                if name in ['observe', 'propose', 'resolve', 'thread_close', 'commitment_close']:
                    landed.append(result['id'])
                    if name == 'propose':
                        with self.store.lock:
                            recent_links = getattr(self.store, '_last_propose_links', None)
                            if recent_links is not None and recent_links[0] == result['id']:
                                landed.extend(recent_links[1])
                                self.store._last_propose_links = None
                            else:
                                landed.extend(link['id'] for link in all_records(self.store)[1] if link['from'] == result['id'])
            except ValidationError as error:
                result, identifier = self.store.refusal(name, Refused('schema', schema_reason(error, arguments, schema)))
                refused.append(identifier)
            except Refused as error:
                from .wake import soft
                if soft(self.store):
                    result = dict(refused=True, failed_check=error.check, reason=error.reason)
                else:
                    result, identifier = self.store.refusal(name, error)
                    refused.append(identifier)
            self.store.audit({'at': utc_now(), 'call': name, 'input': arguments,
                              'output': result, 'landed': landed, 'refused': refused})
            return result

        return await asyncio.to_thread(execute_sync)
