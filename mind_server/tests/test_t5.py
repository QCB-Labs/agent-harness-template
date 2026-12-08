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
    assert s.recall('blobblobblob')['space']['matched']==0
