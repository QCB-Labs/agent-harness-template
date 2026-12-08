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
        stream.write((json.dumps(dict(kind='torn',ranges=[dict(offset=offset,length=len(bad),sha256=hashlib.sha256(bad).hexdigest())]))+'\n').encode())
    store.close()
    store=Store(config)
    landed=store.append('observations',dict(kind='observation',raw='later'),'obs_')
    assert landed['id'] in read_state(store)[0]


def test_unnamed_bad_startup(config):
    store=Store(config); path=store.ledger('observations'); offset=path.stat().st_size
    with path.open('ab') as stream: stream.write(b'{bad\n{"kind":"observation"}\n')
    store.close()
    damaged = Store(config)
    assert damaged.integrity_failed
    assert str(offset) in damaged.integrity_findings[-1]['reason']


def test_link_identity():
    link=dict(kind='link', **{'from':'a'},to='b',index=0,type='derived_from',at='one')
    assert record_id(link,'lnk_') == record_id(dict(link,at='two',recovered=True),'lnk_')
    assert record_id(link,'lnk_') != record_id(dict(link,index=1),'lnk_')


def test_fold_order(config, monkeypatch):
    rows=[dict(id='a',kind='belief',lifecycle='active'),dict(id='b',kind='belief',contests='a',lifecycle='active'),dict(id='e',kind='event',action='resolve',winner='b',loser='a')]
    import itertools
    from mind_server.server_io import append_json
    store=Store(config)
    paths=[]
    for name, row in zip(('z_source','b_proposal','a_event'),rows):
        path=store.ledger(name); append_json(path,row); paths.append(path)
    original_glob=type(store.root).glob
    for shuffled in itertools.permutations(paths):
        monkeypatch.setattr(type(store.root),'glob',lambda path, pattern: iter(shuffled) if path==store.root else original_glob(path,pattern))
        state,_=read_state(store)
        assert state['a']['lifecycle']=='superseded' and state['b']['lifecycle']=='active'
    for order in itertools.permutations(rows):
        state=fold({r['id']:dict(r) for r in order})
        assert state['a']['lifecycle']=='superseded' and state['b']['lifecycle']=='active'


def test_version_two(config):
    store=Store(config); path=store.ledger('observations')
    path.write_text(json.dumps(dict(kind='ledger_header',schema_version=2,ledger='observations'))+'\n')
    store.close()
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

def cognition(store, **fields):
    return store.append('beliefs',dict(kind='belief',at=str(len(read_state(store)[0])),lifecycle='active',**fields),'bel_')['id']


def test_contest_resolve(config):
    from mind_server.proposals import propose
    from mind_server.events import resolve
    from mind_server.queries import inspect
    from mind_server.store import Refused
    store=Store(config); config.layers.L2=True
    a=cognition(store); b=cognition(store,contests=a)
    assert inspect(store,a,1)['record']['lifecycle']=='contested'
    resolve(store,b,a,'better')
    assert inspect(store,a,1)['record']['lifecycle']=='superseded'
    assert inspect(store,b,1)['record']['lifecycle']=='active'
    with pytest.raises(Refused) as error: resolve(store,b,a,'again')
    assert error.value.check=='cannot_resolve'
    c=cognition(store)
    with pytest.raises(Refused) as error: resolve(store,b,c,'none')
    assert error.value.check=='no_contest'


@pytest.mark.parametrize('rel,check', [('contests','cannot_contest'),('supersedes','cannot_supersede')])
def test_final_supersession(config,rel,check):
    from mind_server.proposals import propose
    from mind_server.store import Refused
    store=Store(config); config.layers.L2=True
    a=cognition(store); cognition(store,supersedes=a)
    record=dict(domain=['self'],derived_from=[],content={'statement':'new'},provenance={'type':'inference','source':{'kind':'self'}},**{rel:a})
    with pytest.raises(Refused) as error: propose(store,'belief',record)
    assert error.value.check==check
    record.update(contests=a,supersedes=a)
    with pytest.raises(Refused) as error: propose(store,'belief',record)
    assert error.value.check=='contest_and_supersede'

def matter(kind, **changes):
    content=({'question':'why','closes_when':'known','default_if_untouched':'wait'} if kind=='thread' else {'to':'friend','what':'help','by':'2030-01-01T00:00:00Z','evidence_of_done':'record'})
    record=dict(domain=['self'],provenance={'type':'inference','source':{'kind':'self'}},content=content,derived_from=[])
    record.update(changes)
    return dict(kind=kind,record=record)


@pytest.mark.asyncio
async def test_matter_validation(config):
    from mind_server.server import MindServer
    server=MindServer(config); config.layers.L2=True
    args=matter('thread'); del args['record']['derived_from']
    result=await server.call_tool('propose',args)
    assert result.get('id','').startswith('thr_')
    for missing,check in [('default_if_untouched','no_default'),('question','schema'),('closes_when','schema')]:
        args=matter('thread'); del args['record']['content'][missing]
        assert (await server.call_tool('propose',args))['failed_check']==check
    assert (await server.call_tool('propose',matter('commitment')))['failed_check']=='no_promise'
    args=matter('commitment'); args['record']['content']['by']='tomorrow'
    assert (await server.call_tool('propose',args))['failed_check']=='schema'
    args=matter('thread'); args['record']['derived_from']=['absent']
    assert (await server.call_tool('propose',args))['failed_check']=='unknown_record'
    config.layers.L2=False
    for kind in ('thread','commitment'):
        assert (await server.call_tool('propose',matter(kind)))['failed_check']=='layer_disabled'


@pytest.mark.asyncio
async def test_closing_matters(config):
    from mind_server.server import MindServer
    server=MindServer(config); config.layers.L2=True
    episode=server.store.append('episodes',dict(kind='episode',at='now'),'epi_')['id']
    thread=(await server.call_tool('propose',matter('thread')))['id']
    args=matter('commitment'); args['record']['derived_from']=[episode]
    commitment=(await server.call_tool('propose',args))['id']
    assert read_state(server.store)[0][commitment]['authority']==dict(instruction=False,factual_evidence=False)
    assert (await server.call_tool('commitment_close',dict(id=commitment,how='done')))['failed_check']=='no_evidence'
    assert (await server.call_tool('commitment_close',dict(id=commitment,how='done',evidence=['absent'])))['failed_check']=='no_evidence'
    assert (await server.call_tool('thread_close',dict(id=commitment,how='answered')))['failed_check']=='wrong_kind'
    for name,identifier,how,extra in [('thread_close',thread,'answered',{'note':'yes'}),('commitment_close',commitment,'done',{'evidence':[episode]})]:
        args=dict(id=identifier,how=how,**extra)
        assert (await server.call_tool(name,args))['id'].startswith('evt_')
        assert (await server.call_tool(name,args))['failed_check']=='already_closed'
        config.layers.L2=False
        assert (await server.call_tool(name,args))['failed_check']=='layer_disabled'
        config.layers.L2=True
    assert server.open_threads()['entries']==[] and server.open_commitments()['entries']==[]


def test_resources_order_and_cap(config):
    from mind_server.server import MindServer
    server=MindServer(config)
    for index in reversed(range(52)):
        for kind in ('thread','commitment'):
            content=matter(kind)['record']['content']
            if kind=='commitment': content['by']=f'{2000+index}-01-01T00:00:00Z'
            server.store.append(kind+'s',dict(kind=kind,at=f'{index:03}',content=content),'x_')
    threads=server.open_threads(); commitments=server.open_commitments()
    assert len(threads['entries'])==len(commitments['entries'])==50
    assert threads['omitted']==commitments['omitted']==2
    assert [r['at'] for r in threads['entries']]==[f'{i:03}' for i in range(50)]
    assert [r['by'] for r in commitments['entries']]==[f'{2000+i}-01-01T00:00:00Z' for i in range(50)]
    assert commitments['entries'][0]['overdue'] and not commitments['entries'][-1]['overdue']

@pytest.mark.asyncio
async def test_proposal_contests_transport_and_durability(config,monkeypatch):
    from test_t4 import capture, proposal
    from mind_server.server import MindServer
    from mind_server import server_io
    server=MindServer(config); config.layers.L2=True
    obs=capture(server)['id']
    per=(await server.call_tool('propose',proposal('percept',[obs])))['id']
    a=(await server.call_tool('propose',proposal('belief',[per])))['id']
    b=(await server.call_tool('propose',proposal('impression',[per],contests=a)))['id']
    c=(await server.call_tool('propose',proposal('procedure',[per],contests=b)))['id']
    assert (await server.call_tool('inspect',dict(id=a)))['record']['lifecycle']=='contested'
    before={p.name:p.read_bytes() for p in server.store.root.glob('*.jsonl')}
    calls=[]; real=server_io.os.fsync
    def fsync(fd): calls.append(fd); real(fd)
    monkeypatch.setattr(server_io.os,'fsync',fsync)
    result=await server.call_tool('resolve',dict(winner=b,loser=a,reason='tested'))
    assert result['id'].startswith('evt_') and len(calls)>=2
    assert read_state(server.store)[0][a]['lifecycle']=='superseded'
    assert read_state(server.store)[0][b]['lifecycle']=='contested'
    assert all((server.store.root/name).read_bytes().startswith(data) for name,data in before.items())
    assert (await server.call_tool('resolve',dict(winner=b,loser=obs,reason='wrong')))['failed_check']=='wrong_kind'
    config.layers.L2=False
    assert (await server.call_tool('resolve',dict(winner=b,loser=c,reason='off')))['failed_check']=='layer_disabled'
    config.layers.L2=True
    assert (await server.call_tool('propose',proposal('belief',[per],supersedes=c)))['id']
    assert read_state(server.store)[0][c]['lifecycle']=='superseded'
    from mcp import ClientSession
    from mcp.shared.memory import create_connected_server_and_client_session
    async with create_connected_server_and_client_session(server._mcp_server) as client:
        resources=await client.list_resources()
        assert len(resources.resources)==4
        answer=await client.read_resource('mind://threads/open')
        assert json.loads(answer.contents[0].text)['entries']==[]
        assert json.loads(answer.contents[0].text)['omitted']==0
