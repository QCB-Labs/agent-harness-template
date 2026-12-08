"""T4 proposal validation and append-only evidence links."""
from typing import Literal
from datetime import datetime, timedelta
from jsonschema import validate, ValidationError
from .config import Domain
from .store import SERVER_FIELDS, Refused
from .server_io import utc_now

Kind = Literal['percept', 'episode', 'belief', 'impression', 'procedure', 'ruling']
KINDS = {'percept': ('percepts','per_','reading'), 'episode': ('episodes','epi_','text'),
         'belief': ('beliefs','bel_','statement'), 'impression': ('beliefs','imp_','statement'),
         'procedure': ('beliefs','pro_','statement'), 'ruling': ('rulings','rul_','decision')}
TYPES = ['testimony','system_state','inference','generalisation','self_report','interpretation','direct_observation']
SOURCE = {'type':'object', 'properties': {'kind': {'enum':['self','operator','resident','site','subagent','unknown']},
                                       'id': {'type':'string'}}, 'required':['kind'], 'additionalProperties':False}
REFERENCE = {'oneOf':[{'type':'string'}, {'type':'object', 'properties':{'id':{'type':'string'},'card':{'type':'string'}},
                                        'required':['id','card'],'additionalProperties':False}]}


def all_records(store):
    import json
    records, links = {}, []
    for name in ['observations','percepts','episodes','beliefs','rulings','links','refusals']:
        path = store.root / (name + '.jsonl')
        if not path.exists():
            continue
        store._validate_header(path)
        for line in path.read_text(encoding='utf-8').splitlines()[1:]:
            record = json.loads(line)
            if name == 'links':
                links.append(record)
            else:
                records[record['id']] = record
    return records, links


def ref_id(ref):
    return ref if isinstance(ref, str) else ref['id']


def propose(store, kind, record):
    if not store.config.layers.L2:
        raise Refused('layer_disabled', 'Proposal writes are disabled.')
    if kind not in KINDS:
        raise Refused('schema', 'Unsupported kind.')
    if any(k.startswith('claimed_') for k in record):
        raise Refused('reserved_field', 'claimed_ fields are reserved for the server.')
    if any(k in record for k in ['contests','supersedes']) or record.get('claim_type') == 'absence':
        raise Refused('not_built', 'Absence, contest and supersession are not built.')
    ledger, prefix, body = KINDS[kind]
    provenance = {'type':'object','properties': {'source': SOURCE, 'channel': {}},
                  'required':['source'], 'additionalProperties':False}
    if kind != 'ruling':
        provenance['properties']['type'] = {'enum':TYPES}
        provenance['required'].append('type')
    content_keys = [body, 'reason'] if kind == 'ruling' else [body]
    properties = {'domain':{'type':'array','items':{'enum':list(Domain.__args__)}},
                  'derived_from':{'type':'array','items':REFERENCE}, 'provenance':provenance,
                  'content':{'type':'object', 'properties':{k:{'type':'string'} for k in content_keys},
                             'required':content_keys, 'additionalProperties':False}, 'claim_type':{'const':'positive'}}
    properties.update({k:{} for k in SERVER_FIELDS})
    try:
        validate(record, {'type':'object','properties':properties,
                          'required':['domain','derived_from','provenance','content'], 'additionalProperties':False})
    except ValidationError as error:
        raise Refused('schema', error.message) from error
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
        records, _ = all_records(store)
        ancestors, pending = {}, list(record['derived_from'])
        for ref in record['derived_from']:
            identifier = ref_id(ref)
            if identifier not in records:
                raise Refused('unknown_record','Cited record does not exist.')
            cited = records[identifier]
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
            ancestors[identifier] = records[identifier]
            pending.extend(records[identifier].get('derived_from', []))
        direct = [records[ref_id(r)]['kind'] for r in record['derived_from']]
        allowed = {'percept':['observation'], 'episode':['percept'],
                   'belief':['episode','belief','percept'], 'impression':['episode','belief','percept'],
                   'procedure':['episode','belief','percept'], 'ruling':[]}[kind]
        roots = [r for r in ancestors.values() if r['kind'] == 'observation']
        if (kind == 'ruling' and direct) or (kind != 'ruling' and (not direct or not any(k in allowed for k in direct) or not roots)):
            raise Refused('no_chain','Required evidence chain is missing.')
        fields = {k:v for k,v in record.items() if k not in SERVER_FIELDS}
        fields.update(kind=kind, at=utc_now(), author=store.config.session.model_dump(), provenance=prov,
                      authority=dict(instruction=False,factual_evidence=kind != 'ruling'),
                      external_origin=any(r.get('external_origin',False) for r in ancestors.values()),
                      carried_types=sorted({r['provenance']['type'] for r in roots}), lifecycle='active',
                      claim_type=record.get('claim_type','positive'))
        if 'provenance_channel' in claims:
            fields['claimed_provenance_channel'] = claims.pop('provenance_channel')
        landed = store.record(claims, fields=fields, ledger=ledger, prefix=prefix)
        for index, ref in enumerate(record['derived_from']):
            link = {'kind':'link','from':landed['id'],'to':ref_id(ref),'at':(datetime.fromisoformat(landed['at']) + timedelta(microseconds=index)).isoformat()}
            if isinstance(ref, dict):
                link['card'] = ref['card']
            store.append('links',link,'lnk_')
        return {'id':landed['id'],'at':landed['at']}
