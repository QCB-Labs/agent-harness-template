import json
import pytest
from mind_server.server import MindServer
from mind_server.store import Store, Refused


def rows(server, name):
    path = server.store.root / (name + '.jsonl')
    return [json.loads(x) for x in path.read_text().splitlines()[1:]] if path.exists() else []


def capture(server, **changes):
    from mind_server.observations import ingest
    request = dict(key='test', channel='tool:fixture.read', source={'kind': 'site'}, raw='snapshot',
                   event=dict(client='test', conversation='c', call='1', part=0), status='delivered', route='boundary')
    request.update(changes)
    return ingest(server.store, **request)


def test_version_one_refused(config):
    server = MindServer(config)
    p = server.store.root / 'old.jsonl'
    p.write_text(json.dumps(dict(kind='ledger_header', schema_version=1, ledger='old'))+'\n')
    with pytest.raises(ValueError, match='schema_version'):
        Store(config)


@pytest.mark.parametrize('changes', [dict(key='absent'), dict(channel='forbidden'), dict(source={'kind': 'operator'})])
def test_ingest_permissions(config, changes):
    server = MindServer(config)
    with pytest.raises(Refused) as error:
        capture(server, **changes)
    assert error.value.check == 'ingest_not_allowed'
    assert rows(server, 'observations') == []


def test_effective_subagent_and_cards(config):
    server = MindServer(config)
    cards = ['one', 'two']
    capture(server, channel='subagent:fixture', source={'kind': 'self', 'id': 'child'}, cards=cards)
    r = rows(server, 'observations')[0]
    assert r['provenance']['type'] == 'subagent_report'
    assert r['provenance']['source'] == {'kind': 'subagent', 'id': 'child'}
    assert r['carried_types'] == ['subagent_report'] and r['content']['cards'] == cards
    config.ingest.keys['test'].source_kinds.remove('subagent')
    with pytest.raises(Refused) as error:
        capture(server, channel='subagent:fixture', source={'kind': 'self'})
    assert error.value.check == 'ingest_not_allowed'
    assert len(rows(server, 'observations')) == 1
    header = json.loads((server.store.root/'observations.jsonl').read_text().splitlines()[0])
    assert header['schema_version'] == 2 and 'carried_types' not in header
    _, identifier = server.store.refusal('fixture', Refused('test', 'test'))
    assert identifier and 'carried_types' not in rows(server, 'refusals')[0]
