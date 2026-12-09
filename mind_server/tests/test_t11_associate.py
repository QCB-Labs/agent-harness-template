import pytest
from mind_server.server import MindServer
from mind_server.state import read_state
from mind_server.store import record_id
from mind_server.budgets import size
from test_t11_links import node

async def edge(s,a,b,typ='about',reason='why'):
 r=await s.call_tool('link',dict(**{'from':a},to=b,type=typ,reason=reason)); assert 'id' in r; return r['id']

def setup(config):
 s=MindServer(config); config.layers.L2=True; config.limits.wake_bytes=1000000; return s

@pytest.mark.asyncio
async def test_walk(config):
 s=setup(config); a,b,c,d=[node(s) for _ in range(4)]
 await edge(s,a,b); await edge(s,c,b,'cites','reverse'); await edge(s,c,d)
 r=await s.call_tool('associate',dict(id=a,depth=3)); labels={l['id']:l for l in r['labels']}
 assert a not in labels and [labels[x]['strength'] for x in (b,c,d)]==[1.,.5,.25]
 assert labels[c]['direction']=='incoming' and labels[c]['reason']=='reverse' and labels[c]['type']=='cites'
 assert labels[d]['path']==[a,b,c,d] and labels[d]['hops']==3
 assert len((await s.call_tool('associate',dict(id=a,rels=['about'],depth=3)))['labels'])==1

@pytest.mark.asyncio
async def test_best_paths(config):
 s=setup(config); a,b,c,d=[node(s) for _ in range(4)]
 ab=await edge(s,a,b); ac=await edge(s,a,c); bd=await edge(s,b,d,'cites','b'); cd=await edge(s,d,c,'about','c')
 r=await s.call_tool('associate',dict(id=a)); l=next(l for l in r['labels'] if l['id']==d)
 via_b=(ab,bd)<(ac,cd)
 assert l['path']==[a,b if via_b else c,d]
 assert (l['reason'],l['type'],l['direction'])==(('b','cites','outgoing') if via_b else ('c','about','incoming'))
 await edge(s,a,d,'cites','direct')
 l=next(l for l in (await s.call_tool('associate',dict(id=a)))['labels'] if l['id']==d)
 assert l['strength']==1 and l['path']==[a,d] and l['reason']=='direct'

@pytest.mark.asyncio
@pytest.mark.parametrize('args,check',[(dict(depth=0),'bad_depth'),(dict(depth=4),'bad_depth'),(dict(rels=['unknown']),'bad_type'),(dict(id='missing'),'unknown_record')])
async def test_associate_refuses(config,args,check):
 s=setup(config); a=node(s); assert (await s.call_tool('associate',dict(dict(id=a),**args)))['failed_check']==check

@pytest.mark.asyncio
async def test_superseded_and_hidden(config):
 s=setup(config); a=node(s); b=node(s,'belief'); c=node(s)
 await edge(s,a,b); await edge(s,b,c); node(s,'belief',supersedes=b)
 assert (await s.call_tool('associate',dict(id=a,depth=3)))['labels']==[]
 assert (await s.call_tool('associate',dict(id=b)))['failed_check']=='unknown_record'
 config.layers.L2=False
 assert (await s.call_tool('associate',dict(id=a)))['failed_check']=='layer_disabled'

@pytest.mark.asyncio
async def test_cap_recency_bytes_purity(config):
 s=setup(config); config.limits.associate_entries=3
 a=node(s); targets=[node(s) for _ in range(7)]
 for b in targets: await edge(s,a,b)
 before={p.name:p.read_bytes() for p in s.store.root.glob('*.jsonl') if p.stem!='audit'}
 for depth in (1,2,3):
  r=await s.call_tool('associate',dict(id=a,depth=depth))
  assert len(r['labels'])==3 and r['left_out']==4 and r['bytes']==size(r)
  assert [l['at'] for l in r['labels']]==sorted([str(i+1) for i in range(7)],reverse=True)[:3]
 assert before=={p.name:p.read_bytes() for p in s.store.root.glob('*.jsonl') if p.stem!='audit'}
 from mind_server.wake_budget import read_budget,write_budget
 budget=read_budget(s.store); config.limits.answer_bytes=500
 r=await s.call_tool('associate',dict(id=a)); assert r['bytes']<=500 and r['left_out']>4
 assert read_budget(s.store)['records_returned']==budget['records_returned']
 write_budget(s.store,dict(budget,bytes_spent=config.limits.wake_bytes-1))
 assert (await s.call_tool('associate',dict(id=a)))['failed_check']=='wake_budget_spent'

@pytest.mark.asyncio
@pytest.mark.parametrize('kind,key',[('observation','raw'),('percept','reading'),('episode','text'),('belief','statement'),('impression','statement'),('procedure','statement'),('thread','question'),('commitment','what'),('ruling','decision'),('observation','bytes_ref'),('observation','missing')])
async def test_previews(config,kind,key):
 s=setup(config); a=node(s)
 content={key:'z'*100} if key not in ('bytes_ref','missing') else {key:True}
 if key=='bytes_ref':
  import hashlib
  payload=b'fixture blob'; sha=hashlib.sha256(payload).hexdigest()
  blob=s.store.resolve_blob('blobs/'+sha); blob.parent.mkdir(exist_ok=True); blob.write_bytes(payload)
  content={'bytes_ref':{'sha256':sha,'path':'blobs/'+sha}}
 b=s.store.append('observations' if kind=='observation' else 'beliefs',dict(kind=kind,at='now',content=content),'p_')['id']
 await edge(s,a,b)
 l=(await s.call_tool('associate',dict(id=a)))['labels'][0]
 assert l['preview']==('<blob>' if key=='bytes_ref' else '<missing>' if key=='missing' else 'z'*80)
 assert set(l)==set('id kind at lifecycle type direction hops strength reason path preview'.split())

@pytest.mark.asyncio
async def test_evidence_unchanged(config):
 from test_t4 import capture,proposal
 s=setup(config); obs=capture(s)['id']; per=(await s.call_tool('propose',proposal('percept',[obs])))['id']
 before=(await s.call_tool('inspect',dict(id=obs)))
 a=node(s); await edge(s,a,obs,'cites'); await edge(s,per,a)
 after=await s.call_tool('inspect',dict(id=obs))
 for key in ('record','back','forward'): assert before[key]==after[key]
 b=(await s.call_tool('propose',proposal('belief',[per])))['id']
 state,_=read_state(s.store)
 assert state[b]['external_origin'] and state[b]['carried_types']==['direct_observation']
 # Typed edges cannot supply a chain for a bare percept.
 bare=node(s,'percept'); await edge(s,bare,obs,'cites')
 assert (await s.call_tool('propose',proposal('belief',[bare])))['failed_check']=='no_chain'
