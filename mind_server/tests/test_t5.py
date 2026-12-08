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
