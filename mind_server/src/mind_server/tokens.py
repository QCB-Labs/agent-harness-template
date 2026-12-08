"""Wake-scoped, server-issued absence evidence."""
import hashlib
import json
from copy import deepcopy
from .server_io import utc_now
from .store import Refused


def mint(store, answer, query):
    space = {k: answer['space'][k] for k in ('ledgers', 'kinds', 'since', 'include_superseded')}
    at = utc_now()
    body = dict(query=query, space=space, clock=at, wake=store.config.session.wake)
    token = 'NULL:' + hashlib.sha256(json.dumps(body, sort_keys=True, separators=(',', ':'),
                                               ensure_ascii=False).encode()).hexdigest()[:16]
    try:
        record = store.append('tokens', dict(kind='token', token=token, query=query, space=space,
                                             wake=store.config.session.wake, at=at), 'tok_')
    except (OSError, ValueError):
        answer.update(degraded=True, failed=['tokens'])
        return
    store.issued_tokens[token] = deepcopy(record)
    answer['null_token'] = token


def absence(store, record):
    if not store.config.layers.L3:
        raise Refused('layer_disabled', 'Absence claims are disabled.')
    token = store.issued_tokens.get(record.get('null_token'))
    if token is None or token['wake'] != store.config.session.wake:
        raise Refused('absence_without_token', 'Cite a token minted by this server in this wake.')
    space = record['content'].get('space')
    original = token['space']
    from .recall import SEARCHABLE, utc
    allowed_kinds = {k for values in SEARCHABLE.values() for k in values}
    try:
        valid = (isinstance(space, dict) and set(space) == set(original)
                 and isinstance(space['ledgers'], list) and bool(space['ledgers'])
                 and set(space['ledgers']) <= set(original['ledgers']) & set(SEARCHABLE)
                 and (space['kinds'] is None and original['kinds'] is None
                      or isinstance(space['kinds'], list) and set(space['kinds']) <= allowed_kinds and
                      (original['kinds'] is None or set(space['kinds']) <= set(original['kinds'])))
                 and (space['since'] is None and original['since'] is None
                      or space['since'] is not None and utc(space['since']) is not None
                      and (original['since'] is None or utc(space['since']) >= utc(original['since'])))
                 and type(space['include_superseded']) is bool
                 and (not space['include_superseded'] or original['include_superseded']))
    except (TypeError, KeyError, Refused):
        valid = False
    if not valid:
        raise Refused('space_mismatch', 'Name a nonempty mind-server space no wider than the token space.')
    content = dict(record['content'])
    if 'searched' in content:
        content['claimed_searched'] = content.pop('searched')
    content['searched'] = deepcopy(dict(query=token['query'], space=token['space']))
    record['content'] = content
    record['derived_from'] = list(record['derived_from'])
    if token['id'] not in record['derived_from']:
        record['derived_from'].append(token['id'])
