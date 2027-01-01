"""T4 proposal validation and append-only evidence links."""
from typing import Literal
from datetime import datetime, timedelta
from jsonschema import validate, ValidationError
from .config import Domain
from .store import SERVER_FIELDS, Refused
from .budgets import schema_reason
from .server_io import utc_now

Kind = Literal['percept', 'episode', 'belief', 'impression', 'procedure', 'ruling', 'thread', 'commitment']
KINDS = {'percept': ('percepts','per_','reading'), 'episode': ('episodes','epi_','text'),
         'belief': ('beliefs','bel_','statement'), 'impression': ('beliefs','imp_','statement'),
         'procedure': ('beliefs','pro_','statement'), 'ruling': ('rulings','rul_','decision')}
KINDS.update(thread=('threads','thr_','question'), commitment=('commitments','com_','what'))
TYPES = ['testimony','system_state','inference','generalisation','self_report','interpretation','direct_observation']
SOURCE = {'type':'object', 'properties': {'kind': {'enum':['self','operator','resident','site','subagent','unknown','system']},
                                       'id': {'type':'string'}}, 'required':['kind'], 'additionalProperties':False}
REFERENCE = {'oneOf':[{'type':'string'}, {'type':'object', 'properties':{'id':{'type':'string'},'card':{'type':'string'}},
                                        'required':['id','card'],'additionalProperties':False}]}


from .state import read_state as all_records


def ref_id(ref):
    return ref if isinstance(ref, str) else ref['id']


def prepare(store, kind, record, *, _return_state=False):
    store.guard_fast()
    if not store.config.layers.L2:
        raise Refused('layer_disabled', 'Proposal writes are disabled.')
    if kind not in KINDS:
        raise Refused('schema', 'Unsupported kind.')
    if not isinstance(record, dict):
        raise Refused('schema', 'Expected a proposal object.')
    if any(k.startswith('claimed_') for k in record):
        raise Refused('reserved_field', 'claimed_ fields are reserved for the server.')
    is_absence = record.get('claim_type') == 'absence'
    if is_absence and not store.config.layers.L3:
        raise Refused('layer_disabled', 'Absence claims are disabled.')
    ledger, prefix, body = KINDS[kind]
    provenance = {'type':'object','properties': {'source': SOURCE, 'channel': {}},
                  'required':['source'], 'additionalProperties':False}
    if kind != 'ruling':
        provenance['properties']['type'] = {'enum':TYPES}
        provenance['required'].append('type')
    record = dict(record)
    if kind == 'thread' or is_absence:
        record.setdefault('derived_from', [])
    content_keys = ({'thread':['question','closes_when','default_if_untouched'], 'commitment':['to','what','by','evidence_of_done']}.get(kind) or ([body, 'reason'] if kind == 'ruling' else [body]))
    domains = record.get('domain')
    if isinstance(domains, list) and any(isinstance(d, str) and d not in store.config.domains for d in domains):
        # Name the allowed values: the agent guessed site names twice a wake (1 Jan 2027).
        raise Refused('schema', 'Unknown domain. Allowed: ' + ', '.join(store.config.domains) + '.')
    properties = {'domain':{'type':'array','items':{'enum':list(store.config.domains)}},
                  'derived_from':{'type':'array','items':REFERENCE}, 'provenance':provenance,
                  'content':{'type':'object', 'properties':{k:{'type':'string'} for k in content_keys},
                             'required':([] if kind == 'thread' else content_keys), 'additionalProperties':False}, 'claim_type':{'enum':['positive', 'absence']}, 'null_token':{'type':'string'}}
    if is_absence:
        if kind != 'belief':
            raise Refused('schema', 'Only beliefs may claim absence.')
        properties['content']['properties'].update(space={}, searched={})
    properties.update({k:{} for k in SERVER_FIELDS})
    properties.update({k:{'type':'string'} for k in ('contests','supersedes')})
    try:
        validate(record, {'type':'object','properties':properties,
                          'required':['domain','derived_from','provenance','content'], 'additionalProperties':False})
    except ValidationError as error:
        raise Refused('schema', schema_reason(error)) from error
    content=record['content']
    if kind == 'thread':
        if any(not content.get(k) for k in ('question','closes_when')):
            raise Refused('schema','Thread question and closing condition are required.')
        if not content.get('default_if_untouched'):
            raise Refused('no_default','A thread needs a default.')
    if kind == 'commitment':
        from datetime import timezone
        try:
            by=datetime.fromisoformat(content['by'])
            if by.tzinfo is None or by.utcoffset() != timedelta(0) or any(not content[k] for k in ('to','what','evidence_of_done')):
                raise ValueError('Invalid commitment')
        except ValueError as error:
            raise Refused('schema','Commitment needs nonempty fields and a UTC deadline.') from error
    prov = dict(record['provenance'])
    claims = {k:v for k,v in record.items() if k in SERVER_FIELDS}
    if 'channel' in prov:
        claims['provenance_channel'] = prov.pop('channel')
    prov['channel'] = 'propose'
    if kind == 'ruling':
        if prov['source']['kind'] not in ['self','operator']:
            raise Refused('schema','A ruling must come from self or operator.')
        if prov['source']['kind'] == 'operator':
            raise Refused('operator_ruling_unsigned','Operator rulings require signing.')
    with store.lock:
        records, links = all_records(store)
        if 'contests' in record and 'supersedes' in record:
            raise Refused('contest_and_supersede','Choose one relationship.')
        for rel, check in [('contests','cannot_contest'),('supersedes','cannot_supersede')]:
            if rel in record:
                target=records.get(record[rel], {})
                if kind not in ('belief','impression','procedure') or target.get('kind') not in ('belief','impression','procedure') or target.get('lifecycle') == 'superseded':
                    raise Refused(check,'Target must be live cognition.')
        if kind == 'commitment' and not any(records.get(ref_id(r),{}).get('kind') == 'episode' for r in record['derived_from']):
            raise Refused('no_promise','Cite an episode recording the promise.')
        if is_absence:
            from .tokens import absence
            absence(store, record)
        ancestors, pending = {}, list(record['derived_from'])
        for ref in record['derived_from']:
            identifier = ref_id(ref)
            if identifier not in records:
                raise Refused('unknown_record','Cited record does not exist.')
            cited = records[identifier]
            if cited.get('content', {}).get('missing'):
                raise Refused('no_content', 'This placeholder has no content.')
            if cited['kind'] == 'observation' and cited['status'] not in ['delivered','failed']:
                raise Refused('not_delivered','Observation delivery has not been seen.')
            if isinstance(ref, dict) and (cited['kind'] != 'observation' or ref['card'] not in cited['content'].get('cards', [])):
                raise Refused('card_not_in_observation','Card was not served in that observation.')
        while pending:
            identifier = ref_id(pending.pop())
            if identifier in ancestors:
                continue
            if identifier not in records:
                raise Refused('unknown_record','Ancestor does not exist.')
            ancestor = records[identifier]
            ancestors[identifier] = ancestor
            if is_absence or ancestor.get('claim_type') != 'absence':
                pending.extend(ancestor.get('derived_from', []))
        direct = [records[ref_id(r)]['kind'] for r in record['derived_from']]
        allowed = {'percept':['observation'], 'episode':['percept'],
                   'belief':['episode','belief','percept'] + (['token'] if is_absence else []), 'impression':['episode','belief','percept'],
                   'procedure':['episode','belief','percept'], 'ruling':[], 'thread':[], 'commitment':[]}[kind]
        root_kind = 'token' if is_absence else 'observation'
        roots = [r for r in ancestors.values() if r['kind'] == root_kind]
        if (kind == 'ruling' and direct) or (kind not in ('ruling','thread','commitment') and (not direct or not any(k in allowed for k in direct) or not roots)):
            raise Refused('no_chain','Required evidence chain is missing.')
        fields = {k:v for k,v in record.items() if k not in SERVER_FIELDS}
        fields.update(kind=kind, at=utc_now(), author=store.config.session.model_dump(), provenance=prov,
                      authority=dict(instruction=False, factual_evidence=kind not in ('ruling', 'thread', 'commitment')
                                     and (is_absence or any(r.get('authority', {}).get('factual_evidence') is True for r in roots))),
                      external_origin=any(r.get('external_origin',False) for r in ancestors.values()),
                      carried_types=sorted({r['provenance']['type'] for r in roots if r['kind'] == 'observation'}), lifecycle='active',
                      claim_type=record.get('claim_type','positive'))
        if 'provenance_channel' in claims:
            fields['claimed_provenance_channel'] = claims.pop('provenance_channel')
        from .budgets import size
        from .store import record_id
        row = {**{'claimed_' + k: v for k, v in claims.items()}, **fields}
        if size(dict(row, id=record_id(row, prefix))) > store.config.limits.max_inline_bytes:
            raise Refused('too_large', 'Whole stored record exceeds limits.max_inline_bytes.')
        prepared = (ledger, prefix, row)
        return (prepared, (records, links)) if _return_state else prepared


def land(store, prepared, *, retry=False, state=None):
    from .state import derived_link
    from .associations import automatic_from
    from .store import record_id
    ledger, prefix, row = prepared
    records, links = all_records(store) if state is None else state
    identifier = record_id(row, prefix)
    landed = records.get(identifier) if retry else None
    if landed is None:
        landed = store.append(ledger, row, prefix, max_bytes=store.config.limits.max_inline_bytes)
    existing = {link['id'] for link in links}
    created_links = []
    for link in [*(derived_link(landed, index, ref) for index, ref in enumerate(row['derived_from'])),
                 *automatic_from(store, landed, records)]:
        identifier = record_id(link, 'lnk_')
        if identifier not in existing:
            result = store.append('links', link, 'lnk_')
            existing.add(result['id'])
            created_links.append(result['id'])
        else:
            created_links.append(identifier)
    store._last_propose_links = (landed['id'], created_links)
    return {'id': landed['id'], 'at': landed['at']}


def propose(store, kind, record):
    with store.lock:
        prepared, state = prepare(store, kind, record, _return_state=True)
        return land(store, prepared, state=state)
