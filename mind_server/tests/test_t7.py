import json
import hashlib
import pytest
from mind_server.store import Store, record_id
from mind_server.state import read_state, fold


def test_torn_and_later_write(config):
    store=Store(config)
    path=store.ledger('observations')
    offset=path.stat().st_size
    bad=b'{broken\n'
    with path.open('ab') as stream:
        stream.write(bad)
        stream.write((json.dumps(dict(kind='torn',offset=offset,length=len(bad),sha256=hashlib.sha256(bad).hexdigest()))+'\n').encode())
    store=Store(config)
    landed=store.append('observations',dict(kind='observation',raw='later'),'obs_')
    assert landed['id'] in read_state(store)[0]


def test_unnamed_bad_startup(config):
    store=Store(config); path=store.ledger('observations'); offset=path.stat().st_size
    with path.open('ab') as stream: stream.write(b'{bad\n')
    with pytest.raises(ValueError,match=f'observations.jsonl offset {offset}'): Store(config)


def test_link_identity():
    link=dict(kind='link', **{'from':'a'},to='b',index=0,type='derived_from',at='one')
    assert record_id(link,'lnk_') == record_id(dict(link,at='two',recovered=True),'lnk_')
    assert record_id(link,'lnk_') != record_id(dict(link,index=1),'lnk_')


def test_fold_order():
    rows=[dict(id='a',kind='belief',lifecycle='active'),dict(id='b',kind='belief',contests='a',lifecycle='active'),dict(id='e',kind='event',action='resolve',winner='b',loser='a')]
    import itertools
    for order in itertools.permutations(rows):
        state=fold({r['id']:dict(r) for r in order})
        assert state['a']['lifecycle']=='superseded' and state['b']['lifecycle']=='active'


def test_version_two(config):
    store=Store(config); path=store.ledger('observations')
    path.write_text(json.dumps(dict(kind='ledger_header',schema_version=2,ledger='observations'))+'\n')
    with pytest.raises(ValueError,match='schema_version'): Store(config)

def test_recovery(config):
    from mind_server.state import recover, derived_link
    store=Store(config)
    records=[]
    for kind in ('observation','percept','episode','belief','impression','procedure','ruling','thread','commitment','refusal','event'):
        records.append(store.append(kind+'s',dict(kind=kind,at=kind,derived_from=[]),'x_'))
    proposal=store.append('percepts',dict(kind='percept',at='now',derived_from=[records[0]['id'],records[0]['id']]),'per_')
    expected=[record_id(derived_link(proposal,i,r),'lnk_') for i,r in enumerate(proposal['derived_from'])]
    recover(store)
    state,links=read_state(store)
    assert [l['id'] for l in links]==expected and all(l['recovered'] for l in links)
    audit=[json.loads(line) for line in (store.root/'audit.jsonl').read_text().splitlines()[1:]]
    assert set(audit[0]['landed'])==set(state)|set(expected)
    before={p.name:p.read_bytes() for p in store.root.glob('*.jsonl')}
    recover(store)
    assert before=={p.name:p.read_bytes() for p in store.root.glob('*.jsonl')}
