"""Append-only JSONL storage. No operation edits an existing record."""
import hashlib
import json
import re
from pathlib import Path
from threading import RLock

from .server_io import append_json, utc_now

SERVER_FIELDS = {'id', 'at', 'author', 'used_in', 'authority', 'external_origin', 'carried_types', 'lifecycle'}


class Refused(ValueError):
    def __init__(self, check, reason, what='Supply a valid observation.', *, observation_id=None):
        self.check, self.reason, self.what = check, str(reason)[:300], what
        self.observation_id = observation_id
        super().__init__(reason)


def record_id(record, prefix):
    body = ({k: record.get(k) for k in ('from', 'to', 'card', 'index', 'type')}
            if record.get('kind') == 'link' else {k: v for k, v in record.items() if k != 'id'})
    canonical = json.dumps(body,
                           sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
    return prefix + hashlib.sha256(canonical).hexdigest()[:16]


class Store:
    def __init__(self, config, *, resume=False, writer=None):
        config.safe_names_and_channels()
        self.config = config
        self.root = (Path(config.paths.ledgers) / config.agent).resolve()
        from .writer import WriterLock
        self.writer = WriterLock(self.root) if writer is None else writer
        self.lock = RLock()
        self.unhealthy = False
        from .server_io import owners
        owners[str(self.root)] = self
        try:
            self._initialize(resume)
        except BaseException:
            self.close()
            raise

    def _initialize(self, resume):
        config = self.config
        self.starting = True
        from .integrity import check_bytes, state_file
        self.integrity_findings, self.manifests = check_bytes(self)
        self.expected_ledgers = set(self.manifests[-1]['ledgers']) if self.manifests else set()
        self.integrity_failed = False
        from .capture_http import mapping, resume_wake
        try:
            registrations = mapping(self)
        except (OSError, ValueError):
            self.integrity_failed = True
            self.integrity_findings.append(dict(kind='wake_registry_invalid'))
            state_file(self, 'integrity', dict(findings=self.integrity_findings, passed=False))
            self.starting = False
            return
        from .integrity import required_findings
        required = required_findings(self)
        from .wake import snapshot, details, acceptance
        self.startup_snapshot = snapshot(self)
        # Match the offline acceptance view before any permitted crash repair.
        self.starting = False
        try:
            findings, _, _, _, unreadable = details(self)
            if resume and not (required or unreadable or self.integrity_findings):
                resume_wake(self, registrations)
                findings = details(self)[0]
            self.accepted = acceptance(self, findings, self.startup_snapshot)
        finally:
            self.starting = True
        if required:
            self.integrity_findings.extend(required)
            self.integrity_failed = True
        # Startup retains T7's strict parsing rule, even for damaged canaries.
        from .state import ledger_rows
        try:
            from .torn import repair
            repair(self)
            for path in self.root.glob('*.jsonl'):
                self._validate_header(path)
                list(ledger_rows(path))
        except (ValueError, OSError) as error:
            if 'unsupported schema_version' in str(error):
                self.close()
                raise
            self.integrity_failed = True
            self.integrity_findings.append(dict(kind='parse_failure', reason=str(error)))
        if self.integrity_failed:
            state_file(self, 'integrity', dict(findings=self.integrity_findings, passed=False))
            self.starting = False
            return
        if resume and not self.integrity_findings:
            resume_wake(self, registrations)
        from .foundation import initialize as initialize_foundation
        initialize_foundation(self)
        from .canaries import initialize
        if not self.integrity_findings or self.accepted:
            initialize(self)
        for name in ('tokens', 'links', 'events'):
            if name not in self.expected_ledgers or (self.root / (name + '.jsonl')).exists():
                self.ledger(name)
        self.ledger('audit')
        self.ledger('manifests')
        from .tokens import restore
        self.issued_tokens = restore(self) if not self.integrity_findings else {}
        from .capture import rebuild, recover_resolutions
        if not self.integrity_findings:
            recover_resolutions(self)
        rebuild(self)
        if self.anchor_repair is not None and (not self.integrity_findings or self.accepted):
            from .integrity import atomic
            atomic(Path(self.config.paths.state) / 'manifest-anchor.json', self.anchor_repair)
            from .wake import own_auxiliary_write
            own_auxiliary_write(self, 'manifest_anchor')
            self.audit(dict(at=utc_now(), call='repair_manifest_anchor', anchor=self.anchor_repair))
        self.starting = False

    def latch(self):
        self.unhealthy = True
        try:
            from .integrity import atomic
            atomic(Path(self.config.paths.state) / 'unhealthy.json', dict(at=utc_now(), writer_healthy=False))
        except Exception:
            pass

    def durability_barrier(self):
        import os
        from .wake import soft
        if self.integrity_failed or soft(self):
            if (Path(self.config.paths.state) / 'unhealthy.json').exists():
                self.unhealthy = True
            return
        try:
            for path in self.root.glob('*.jsonl'):
                with path.open('ab') as stream:
                    stream.flush()
                    os.fsync(stream.fileno())
        except Exception:
            self.latch()
            raise
        (Path(self.config.paths.state) / 'unhealthy.json').unlink(missing_ok=True)

    def close(self):
        self.writer.close()

    def _validate_header(self, path):
        with path.open('r', encoding='utf-8') as stream:
            try:
                header = json.loads(next(stream))
            except (StopIteration, ValueError) as error:
                raise ValueError(f'invalid ledger header: {path.name}') from error
        if isinstance(header, dict) and type(header.get('schema_version')) is int and header['schema_version'] != 8:
            raise ValueError(f'unsupported schema_version: {path.name}')
        if (not isinstance(header, dict) or header.get('kind') != 'ledger_header' or header.get('schema_version') != 8
                or header.get('ledger') != path.stem):
            raise ValueError(f'invalid ledger header: {path.name}')

    def ledger(self, name):
        if not re.fullmatch(r'[a-z_]+', name):
            raise ValueError('invalid ledger name')
        path = self.root / f'{name}.jsonl'
        if path.exists():
            self._validate_header(path)
        else:
            from .canaries import registered
            if registered(self, name) or name in self.expected_ledgers:
                raise OSError('Registered ledger is missing: ' + name)
            append_json(path, {'kind': 'ledger_header', 'schema_version': 8,
                               'ledger': name, 'created_at': utc_now()})
        return path

    def guard(self):
        if self.unhealthy:
            raise Refused('writer_unhealthy', 'Restart after durable recovery before writing.')
        from .wake import refresh, soft
        refresh(self)
        if self.integrity_failed or soft(self):
            raise Refused('integrity_failed', 'Repair the ledgers before writing.')

    def append(self, ledger, record, prefix, max_bytes=None):
        with self.lock:
            if not getattr(self, 'starting', False) and ledger != 'refusals':
                self.guard()
            identifier = record_id(record, prefix)
            if max_bytes is not None:
                from .budgets import size
                if size(dict(record, id=identifier)) > max_bytes:
                    raise Refused('too_large', f'Whole stored record exceeds limits.max_inline_bytes ({max_bytes}).')
            path = self.ledger(ledger)
            from .state import ledger_rows
            if any(r.get('id') == identifier for r in ledger_rows(path)):
                raise Refused('id_collision', 'An id already exists in this ledger.')
            record = dict(record, id=identifier)
            append_json(path, record)
            return record

    def record(self, caller, *, fields, ledger='observations', prefix='obs_', max_bytes=None):
        if any(key.startswith('claimed_') for key in caller):
            raise Refused('reserved_field', 'claimed_ fields are reserved for the server.')
        moved = {('claimed_' + key if key in SERVER_FIELDS else key): value for key, value in caller.items()}
        # Trusted fields always win; supplied server fields survive only as claims.
        return self.append(ledger, {**moved, **fields}, prefix, max_bytes=max_bytes)

    def audit(self, entry):
        with self.lock:
            if self.integrity_failed:
                raise Refused('integrity_failed', 'No ledger writes in hard integrity mode.')
            from .auth import identity
            context = identity.get()
            append_json(self.ledger('audit'), dict(entry, **(context or {})))

    def refusal(self, call, failure):
        output = {'refused': True, 'failed_check': failure.check,
                  'reason': failure.reason, 'what_would_pass': failure.what}
        from .wake import soft
        if soft(self):
            return output, None
        record = self.append('refusals', {'kind': 'refusal', 'at': utc_now(),
                             'author': self.config.session.model_dump(),
                             'content': {'call': call, **{k: v for k, v in output.items() if k != 'refused'}}}, 'ref_')
        return output, record['id']

    def resolve_blob(self, relative):
        base = (self.root / 'blobs').resolve()
        candidate = (self.root / relative).resolve()
        if not candidate.is_relative_to(base) or candidate == base:
            raise Refused('invalid_blob', 'Blob path must resolve inside blobs/.')
        return candidate
