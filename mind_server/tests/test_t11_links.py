import pytest
from mind_server.server import MindServer
from mind_server.state import read_state
from test_t7 import matter


def node(server, kind='thread', **extra):
    return server.store.append({'belief':'beliefs'}.get(kind,kind+'s'),dict(kind=kind,at=str(len(read_state(server.store)[0])),lifecycle='active',content={'question':'hello'},**extra),'x_')['id']

@pytest.mark.asyncio
@pytest.mark.parametrize('typ,a,b,ok',[(t,a,b, (t in ('about','cites') or t=='from' and a=='commitment' and b=='thread' or t=='serves' and a in ('thread','commitment') and b in ('thread','commitment','ruling'))) for t in ('about','cites','from','serves') for a in ('thread','commitment','belief') for b in ('thread','commitment','ruling','observation')])
async def test_kind_rules(config,typ,a,b,ok):
 s=MindServer(config); config.layers.L2=True
 x=node(s,a); y=node(s,b)
 r=await s.call_tool('link',dict(**{'from':x},to=y,type=typ,reason='why'))
 assert ('id' in r)==ok
 if not ok: assert r['failed_check']=='wrong_kind'

@pytest.mark.asyncio
@pytest.mark.parametrize('change,check',[(dict(type=None),'bad_type'),(dict(type='other'),'bad_type'),(dict(reason=''),'schema'),(dict(reason=None),'schema'),(dict(to='absent'),'unknown_record'),(dict(to='SELF'),'self_link'),(dict(to='STATUS'),'wrong_kind')])
async def test_link_refusals(config,change,check):
 s=MindServer(config); config.layers.L2=True
 x=node(s); y=node(s)
 if change.get('to')=='SELF': change=dict(to=x)
 if change.get('to')=='STATUS': change=dict(to=s.store.append('observations',dict(kind='status',of=x,status='delivered',route='boundary'),'s_')['id'])
 args=dict(**{'from':x},to=y,type='about',reason='why'); args.update(change)
 assert (await s.call_tool('link',args))['failed_check']==check

@pytest.mark.asyncio
async def test_duplicate_and_layer(config):
 s=MindServer(config); config.layers.L2=True
 x=node(s); y=node(s)
 args=dict(**{'from':x},to=y,type='about',reason='why')
 first=await s.call_tool('link',args); assert 'id' in first
 rows=read_state(s.store)[1]; assert len(rows)==1
 assert rows[0]['card'] is None and rows[0]['index'] is None and rows[0]['author']==config.session.model_dump()
 args['reason']='changed'; again=await s.call_tool('link',args)
 assert again.get('duplicate'), again
 assert again['duplicate'] and again['id']==first['id'] and len(read_state(s.store)[1])==1
 config.layers.L2=False
 assert (await s.call_tool('link',args))['failed_check']=='layer_disabled'

@pytest.mark.asyncio
@pytest.mark.parametrize('crash',[False,True])
async def test_automatic_from(config,monkeypatch,crash):
 s=MindServer(config); config.layers.L2=True
 t=node(s); e=node(s,'episode'); args=matter('commitment'); args['record']['derived_from']=[e,t]
 original=s.store.append
 def append(ledger,record,*a,**kw):
  if crash and record.get('type')=='from': raise OSError('crash')
  return original(ledger,record,*a,**kw)
 monkeypatch.setattr(s.store,'append',append)
 if crash:
  with pytest.raises(OSError): await s.call_tool('propose',args)
  s.store.close(); s=MindServer(config)
 else: await s.call_tool('propose',args)
 links=[l for l in read_state(s.store)[1] if l['type']=='from']
 assert len(links)==1 and links[0]['to']==t and links[0]['reason']=='commitment derived from thread'
 s.store.close(); s=MindServer(config)
 assert len([l for l in read_state(s.store)[1] if l['type']=='from'])==1


def test_schema_six_refused(config):
 from mind_server.store import Store
 s=Store(config); p=s.ledger('observations'); p.write_text('{"kind":"ledger_header","ledger":"observations","schema_version":6}\n'); s.close()
 with pytest.raises(ValueError,match='schema_version'): Store(config)
