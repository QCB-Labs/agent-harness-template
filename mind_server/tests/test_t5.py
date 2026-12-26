import pytest
from mind_server.server import MindServer
from mind_server.store import Refused


def fixture(server):
    rows=[]
    for i, (kind, ledger, content, extra) in enumerate([
        ('observation','observations',{'raw':'Alpha'},{}),
        ('belief','beliefs',{'statement':'alpha'},{}),
        ('belief','beliefs',{'statement':'Beta'},{'contests':'PLACEHOLDER'}),
        ('thread','threads',{'question':'ALPHA'},{}),
    ]):
        if extra: extra['contests']=rows[1]['id']
        rows.append(server.store.append(ledger,dict(kind=kind,content=content,at=f'2026-12-0{i+1}T00:00:00Z',lifecycle='active',**extra),'x_'))
    server.store.append('events',dict(kind='event',action='resolve',winner=rows[2]['id'],loser=rows[1]['id']),'evt_')
    return rows


@pytest.mark.asyncio
async def test_recall_filters(config):
    config.layers.L2=True
    s=MindServer(config); rows=fixture(s)
    a=await s.call_tool('recall',{'query':'alpha'})
    assert [r['id'] for r in a['records']]==[rows[3]['id'],rows[0]['id']]
    assert a['space']['scanned']==4 and a['space']['matched']==2
    a=s.recall('alpha',include_superseded=True)
    assert a['records'][1]['lifecycle']=='superseded'
    assert s.recall('',since='2026-12-04T00:00:00Z')['space']['scanned']==1
    assert s.recall('',kinds=['observation'])['records'][0]['id']==rows[0]['id']
    config.layers.L2=False
    assert s.recall('',ledgers=['beliefs'])['space']['off']==['beliefs']
    assert not s.recall('',ledgers=['beliefs'])['records']
    config.layers.L2=True
    s.store.append('beliefs',dict(kind='belief',content={'nested':['ALPHA']},at='2026-12-05T00:00:00Z',lifecycle='active',contests=rows[2]['id']),'bel_')
    assert s.recall('alpha')['records'][0]['lifecycle']=='contested'
    for limit in (0,21):
        a=await s.call_tool('recall',dict(query='',limit=limit))
        assert a['failed_check']=='over_budget' and 'recall_per_call' in a['reason']
    for args in ({'ledgers':['links']},{'kinds':['event']}):
        assert (await s.call_tool('recall',dict(query='',**args)))['failed_check']=='not_searchable'
    assert s.recall('over_budget',ledgers=['refusals'])['records'][0]['lifecycle']=='active'
    with pytest.raises(Refused): s.recall('',since='2026-01-01')

def test_write_size(config, monkeypatch):
    from test_t7 import matter
    from mind_server.proposals import propose
    from mind_server.state import read_state
    from mind_server.budgets import size
    monkeypatch.setattr('mind_server.proposals.utc_now',lambda:'2026-12-08T00:00:00Z')
    config.layers.L2=True
    s=MindServer(config)
    args=matter('thread')
    landed=propose(s.store,**args)
    base=read_state(s.store)[0][landed['id']]; base.pop('open')
    config.limits.max_inline_bytes=size(base)+100
    args['record']['content']['question']+='x'*100
    assert propose(s.store,**args)['id']
    args['record']['content']['question']+='x'
    before={p.name:p.read_bytes() for p in s.store.root.glob('*.jsonl')}
    with pytest.raises(Refused) as error: propose(s.store,**args)
    assert error.value.check=='too_large'
    args=matter('thread');args['record']['id']='x'*50000
    with pytest.raises(Refused) as error: propose(s.store,**args)
    assert error.value.check=='too_large'
    assert before=={p.name:p.read_bytes() for p in s.store.root.glob('*.jsonl')}


@pytest.mark.parametrize('key,value', [('answer_bytes',19999),('wake_bytes',19999)])
def test_startup_byte_rules(config_path,key,value):
    import json
    from mind_server.config import load_config
    c=json.loads(config_path.read_text());c['limits'][key]=value
    config_path.write_text(json.dumps(c))
    with pytest.raises(ValueError,match=key): load_config(config_path)


def test_recall_bytes_labels_and_blobs(config):
    config.limits.wake_bytes=200000
    from mind_server.budgets import size
    s=MindServer(config)
    for i in range(5):
        s.observe(raw=str(i)*9000)
    answer=s.recall('')
    assert answer['bytes']==size(answer)<=config.limits.answer_bytes
    assert answer['left_out']==5-len(answer['records'])>0
    assert all(len(r['content']['raw'])==9000 for r in answer['records'])
    escaped=s.observe(raw='\x00'*15000)['id']
    answer=s.recall('',ledgers=['observations'],limit=1)
    assert answer['records'][0]['id']==escaped and answer['records'][0]['oversize']
    assert 'content' not in answer['records'][0]
    assert answer['bytes']==size(answer)<=20000
    blob=s.observe(raw='blob'*5000)['id']
    answer=s.recall('',limit=1)
    r=answer['records'][0]
    assert r['id']==blob and r['content']['size']==20000 and 'raw' not in r['content']
    assert r['content']['bytes_ref']['sha256']
    assert s.recall('blobblobblob')['space']['matched']==1

def budget_path(config):
    from pathlib import Path
    return Path(config.paths.state)/'budget.json'


def set_budget(config, spent=0, records=0):
    import json
    p=budget_path(config);p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(dict(wake=config.session.wake,bytes_spent=spent,records_returned=records)))


@pytest.mark.asyncio
async def test_shared_wake_and_transport(config):
    import json
    from mind_server.budgets import size
    from mind_server.wake_budget import read_budget
    from mcp.shared.memory import create_connected_server_and_client_session
    s=MindServer(config); obs=s.observe(raw='hello')['id']
    answers=[s.recall(''),s.inspect(obs),s.recent_observations(),s.open_threads(),s.open_commitments()]
    total=0
    for a in answers:
        total+=a['bytes']
        assert a['bytes']==size(a) and a['wake_bytes_left']==config.limits.wake_bytes-total
    assert read_budget(s.store)['bytes_spent']==total
    assert read_budget(s.store)['records_returned']==1
    s.whoami()
    assert read_budget(s.store)['bytes_spent']==total
    assert s.recent_observations()['omitted']==0
    async with create_connected_server_and_client_session(s._mcp_server) as client:
        for uri in ('mind://threads/open','mind://commitments/open'):
            a=await client.read_resource(uri)
            text=a.contents[0].text
            assert len(text.encode())==json.loads(text)['bytes']
        a=await client.call_tool('recall',{'query':''})
        assert len(a.content[0].text.encode())==a.structuredContent['bytes']
    before=read_budget(s.store)
    assert (await s.call_tool('recall',dict(query='',limit=21)))['refused']
    assert read_budget(s.store)==before


def test_little_left_and_record_count(config):
    from mind_server.wake_budget import read_budget
    s=MindServer(config)
    for i in range(8): s.observe(raw=str(i)*1000)
    set_budget(config,spent=config.limits.wake_bytes-500)
    a=s.recall('')
    assert a['records']==[] and a['left_out']==8
    assert 0<=a['wake_bytes_left']<500
    set_budget(config,spent=config.limits.wake_bytes-1)
    with pytest.raises(Refused) as e: s.recall('')
    assert e.value.check=='wake_budget_spent' and '47999' in e.value.reason and '48000' in e.value.reason
    set_budget(config,records=195)
    a=s.recall('')
    assert len(a['records'])==5 and a['left_out']==3 and a['records_left']==0
    assert read_budget(s.store)['records_returned']==200
    with pytest.raises(Refused) as e: s.recall('')
    assert e.value.check=='wake_budget_spent'


@pytest.mark.asyncio
async def test_resource_refusal_and_unreadable(config, config_path, monkeypatch, capsys):
    import json
    from test_t4 import rows
    from mind_server.wake_budget import read_budget
    s=MindServer(config); obs=s.observe(raw='data')['id']
    set_budget(config,spent=config.limits.wake_bytes)
    for fn in (s.open_threads,s.open_commitments):
        a=fn(); assert a['failed_check']=='wake_budget_spent'
    assert len(rows(s,'refusals'))==2
    assert all(r['refused'] for r in rows(s,'audit')[-2:])
    assert read_budget(s.store)['bytes_spent']==config.limits.wake_bytes
    budget_path(config).write_text('{broken')
    for name,args in [('recall',{'query':''}),('inspect',{'id':obs}),('recent_observations',{})]:
        assert (await s.call_tool(name,args))['failed_check']=='budget_state_unreadable'
    for fn in (s.open_threads,s.open_commitments):
        assert fn()['failed_check']=='budget_state_unreadable'
    assert s.whoami()['wake']==config.session.wake
    assert budget_path(config).read_text()=='{broken'
    from mind_server.cli import main
    import sys
    monkeypatch.setattr(sys, 'argv', ['mind-server', '--config', str(config_path), 'status'])
    s.store.close()  # Offline status takes the writer lock.
    main()
    assert json.loads(capsys.readouterr().out)['budget']['failed_check']=='budget_state_unreadable'
    from mcp.shared.memory import create_connected_server_and_client_session
    set_budget(config,spent=config.limits.wake_bytes)
    async with create_connected_server_and_client_session(s._mcp_server) as client:
        result=await client.read_resource('mind://threads/open')
        assert json.loads(result.contents[0].text)['failed_check']=='wake_budget_spent'



def test_restart_and_new_wake(config):
    from mind_server.wake_budget import read_budget
    s=MindServer(config);s.observe(raw='hi');a=s.recall('')
    s.store.close()
    b=MindServer(config)
    assert read_budget(b.store)['bytes_spent']==a['bytes']
    assert read_budget(b.store)['records_returned']==1
    config.session.wake+=1
    b.store.close()
    c=MindServer(config)
    a=c.recall('')
    assert read_budget(c.store)['bytes_spent']==a['bytes']
    assert read_budget(c.store)['records_returned']==1
    assert a['wake_bytes_left']==config.limits.wake_bytes-a['bytes']


def test_budget_write_failure(config,monkeypatch):
    from mind_server import wake_budget
    s=MindServer(config);s.observe(raw='hi')
    set_budget(config)
    before=budget_path(config).read_bytes()
    def fail(*args): raise OSError('injected')
    monkeypatch.setattr(wake_budget.os,'replace',fail)
    with pytest.raises(Refused) as e: s.recall('')
    assert e.value.check=='budget_state_unwritable'
    assert budget_path(config).read_bytes()==before
    assert list(budget_path(config).parent.iterdir())==[budget_path(config)]


def test_inspect_caps(config):
    from mind_server.budgets import size
    s=MindServer(config)
    root=s.observe(raw='raw')['id']
    for i in range(5):
        s.store.append('percepts',dict(kind='percept',at='2026-12-08T00:00:00Z',content={'reading':str(i)*1000},derived_from=[root]),'per_')
    # Links are derived at startup recovery, just as on restart.
    from mind_server.state import recover
    recover(s.store)
    config.limits.inspect_entries=3
    a=s.inspect(root)
    assert len(a['forward'])==2 and a['left_out']==3
    assert a['bytes']==size(a)<=config.limits.inspect_bytes
    config.limits.inspect_entries=50
    config.limits.inspect_bytes=2000
    a=s.inspect(root)
    assert a['bytes']==size(a)<=2000 and a['left_out']>0
    big=s.observe(raw='\x00'*15000)['id']
    a=s.inspect(big)
    assert a['record']['oversize'] and a['bytes']==size(a)<=2000


def test_budget_lock(config, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from mind_server.wake_budget import read_budget
    s=MindServer(config);s.observe(raw='hi')
    from mind_server import wake_budget
    for name in ('read_budget','pack','write_budget'):
        original=getattr(wake_budget,name)
        def checked(store,*args,_original=original,**kwargs):
            assert store.lock._is_owned()
            return _original(store,*args,**kwargs)
        monkeypatch.setattr(wake_budget,name,checked)
    with ThreadPoolExecutor(max_workers=4) as pool:
        answers=list(pool.map(lambda _:s.recall(''),range(8)))
    b=read_budget(s.store)
    assert b['bytes_spent']==sum(a['bytes'] for a in answers)
    assert b['records_returned']==8

def test_byte_fixed_point_boundaries():
    from mind_server.budgets import measure,serialize
    import json
    for remaining in (165,1066,10000,48000):
        a=measure(dict(entries=[],omitted=0),remaining)
        text=serialize(a)
        assert a['bytes']==len(text.encode())
        assert a['wake_bytes_left']==remaining-a['bytes']
        assert json.loads(text)==a
