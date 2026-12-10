import json
import pytest
from mind_server.server import MindServer
from mind_server.store import Store, Refused


def rows(server, name):
    path = server.store.root / (name + '.jsonl')
    return [r for r in map(json.loads, path.read_text().splitlines()[1:]) if r.get('kind') != 'canary'] if path.exists() else []


def capture(server, **changes):
    from mind_server.observations import ingest
    request = dict(key='test', channel='tool:fixture.read', source={'kind': 'site'}, raw='snapshot',
                   event=dict(client='test', conversation='c', call='1', part=0), status='delivered', route='boundary')
    request.update(changes)
    return ingest(server.store, **request)


def test_version_one_refused(config):
    from pathlib import Path
    root = Path(config.paths.ledgers) / config.agent
    root.mkdir(parents=True)
    p = root / 'old.jsonl'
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
    assert header['schema_version'] == 8 and 'carried_types' not in header
    _, identifier = server.store.refusal('fixture', Refused('test', 'test'))
    assert identifier and 'carried_types' not in rows(server, 'refusals')[0]

def proposal(kind, refs, **changes):
    body = {'percept': {'reading': 'read'}, 'episode': {'text': 'experienced'}, 'ruling': {'decision':'choose','reason':'because'}}.get(kind, {'statement':'conclude'})
    record = dict(domain=['self'], derived_from=refs, content=body,
                  provenance={'source':{'kind':'self'}} if kind == 'ruling' else {'type':'inference','source':{'kind':'self'}})
    record.update(changes)
    return dict(kind=kind, record=record)


@pytest.mark.asyncio
async def test_chain_and_claims(config):
    config.layers.L2 = True
    server = MindServer(config)
    obs = capture(server, channel='subagent:fixture', cards=['one'])['id']
    per = await server.call_tool('propose', proposal('percept', [{'id':obs,'card':'one'}]))
    epi = await server.call_tool('propose', proposal('episode', [per['id']]))
    for kind, prefix in [('belief','bel_'),('impression','imp_'),('procedure','pro_')]:
        args = proposal(kind, [epi['id']], external_origin=False, carried_types=[], authority={}, used_in=[],
                        at='fake', author={}, id='fake', lifecycle='gone', claim_type='positive')
        args['record']['provenance']['channel']='forged'
        result = await server.call_tool('propose', args)
        assert result['id'].startswith(prefix)
        r = rows(server, 'beliefs')[-1]
        assert r['external_origin'] and r['carried_types'] == ['subagent_report']
        assert r['claimed_external_origin'] is False and r['claimed_carried_types'] == []
        assert r['provenance']['channel']=='propose' and r['claimed_provenance_channel']=='forged'
        assert 'used_in' not in r and r['claimed_used_in']==[] and r['authority']==dict(instruction=False,factual_evidence=True)
    assert per['id'].startswith('per_') and epi['id'].startswith('epi_')
    links = rows(server, 'links')
    assert len(links)==5 and links[0]['card']=='one'
    assert all('carried_types' not in r for r in links)
    audit = rows(server, 'audit')[-1]
    assert len(audit['landed'])==2 and audit['landed'][0]==result['id']


@pytest.mark.asyncio
@pytest.mark.parametrize('kind,refs,changes,check', [
    ('belief',[],{},'no_chain'), ('percept',['unknown'],{},'unknown_record'),
    ('belief',[],{'claim_type':'absence'},'layer_disabled'), ('belief',[],{'contests':[]},'schema'),
    ('belief',[],{'supersedes':[]},'schema'), ('percept',[],{'typo':True},'schema'),
    ('percept',[],{'claimed_id':'x'},'reserved_field'),
    ('percept',[],{'provenance':{'type':'subagent_report','source':{'kind':'self'}}},'schema'),
    ('percept',[],{'provenance':{'type':'self','source':{'kind':'self'}}},'schema'),
    ('ruling',[],{'provenance':{'type':'inference','source':{'kind':'self'}}},'schema'),
    ('ruling',[],{'provenance':{'source':{'kind':'operator'}}},'operator_ruling_unsigned'),
    ('thread',[],{},'schema')])
async def test_proposal_refusals(config, kind, refs, changes, check):
    config.layers.L2=True
    server=MindServer(config)
    r=await server.call_tool('propose',proposal(kind,refs,**changes))
    assert r['failed_check']==check
    assert rows(server,'links')==[]
    assert len(rows(server,'refusals'))==1 and len(rows(server,'audit')[-1]['refused'])==1


@pytest.mark.asyncio
@pytest.mark.parametrize('status', ['generated','unconfirmed','missing_result','delivered','failed'])
async def test_delivery_and_card_gate(config,status):
    config.layers.L2=True
    server=MindServer(config)
    obs=capture(server,status='generated' if status=='unconfirmed' else status,raw=None if status=='missing_result' else 'snapshot',cards=['yes'])['id']
    if status=='unconfirmed':
        from mind_server.capture import rebuild, change_status
        change_status(server.store,rebuild(server.store)[obs],'unconfirmed','drain')
    before=(server.store.root/'observations.jsonl').read_bytes()
    r=await server.call_tool('propose',proposal('percept',[{'id':obs,'card':'yes'}]))
    if status in ['delivered','failed']:
        assert r['id']
        bad=await server.call_tool('propose',proposal('percept',[{'id':obs,'card':'no'}]))
        assert bad['failed_check']=='card_not_in_observation'
        assert len(rows(server,'percepts'))==1 and len(rows(server,'links'))==1
    else:
        assert r['failed_check']==('no_content' if status=='missing_result' else 'not_delivered')
        assert rows(server,'percepts')==[] and rows(server,'links')==[]
        assert rows(server,'refusals') and rows(server,'audit')[-1]['refused']
    assert (server.store.root/'observations.jsonl').read_bytes()==before


@pytest.mark.asyncio
async def test_ruling_and_layer_and_direct_chain(config):
    server=MindServer(config)
    assert (await server.call_tool('propose',proposal('ruling',[])))['failed_check']=='layer_disabled'
    assert len(rows(server,'refusals'))==1
    config.layers.L2=True
    result=await server.call_tool('propose',proposal('ruling',[]))
    ruling=rows(server,'rulings')[0]
    assert result['id'].startswith('rul_') and not ruling['authority']['factual_evidence']
    assert ruling['external_origin'] is False and ruling['carried_types']==[] and 'type' not in ruling['provenance']
    obs=capture(server)['id']
    assert (await server.call_tool('propose',proposal('episode',[obs])))['failed_check']=='no_chain'
    assert (await server.call_tool('propose',proposal('belief',[obs])))['failed_check']=='no_chain'
    per=await server.call_tool('propose',proposal('percept',[obs]))
    bel=await server.call_tool('propose',proposal('belief',[per['id']]))
    assert bel['id'] and rows(server,'beliefs')[0]['author']['wake']==config.session.wake


@pytest.mark.asyncio
async def test_inspect_branching(config):
    config.layers.L2=True
    server=MindServer(config)
    obs=capture(server,cards=['card'])['id']
    ref={'id':obs,'card':'card'}
    a=(await server.call_tool('propose',proposal('percept',[ref])))['id']
    b=(await server.call_tool('propose',proposal('percept',[obs])))['id']
    belief=(await server.call_tool('propose',proposal('belief',[a,b])))['id']
    before={p.name:p.read_bytes() for p in server.store.root.glob('*.jsonl') if p.stem!='audit'}
    one=await server.call_tool('inspect',dict(id=belief))
    three=await server.call_tool('inspect',dict(id=belief,depth=3))
    assert one['depth']==1 and [x['record']['id'] for x in one['back']]==[a,b]
    assert len(three['back'])==3 and three['back'][-1]['record']['id']==obs
    assert three['back'][-1]['via']==ref and three['back'][-1]['hops']==2
    f=await server.call_tool('inspect',dict(id=obs,depth=3))
    assert f['record']['used_in']==[a,b]
    assert [x['record']['id'] for x in f['forward']]==[a,b,belief]
    assert f['forward'][0]['via']=={'id':a,'card':'card'}
    assert f['forward'][-1]['hops']==2
    assert all((server.store.root/name).read_bytes()==data for name,data in before.items())


@pytest.mark.asyncio
@pytest.mark.parametrize('args,check', [(dict(id='unknown'),'unknown_record'),(dict(id='unknown',depth=0),'bad_depth'),(dict(id='unknown',depth=6),'bad_depth')])
async def test_inspect_refusals(config,args,check):
    server=MindServer(config)
    assert (await server.call_tool('inspect',args))['failed_check']==check
    assert len(rows(server,'refusals'))==1


@pytest.mark.asyncio
async def test_recent_wake_order_preview_and_limit(config, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from itertools import count
    from mind_server import observations
    ticks = count()
    monkeypatch.setattr(observations, 'utc_now', lambda: (datetime(2026, 12, 8, tzinfo=timezone.utc) + timedelta(seconds=next(ticks))).isoformat())
    server=MindServer(config)
    old=capture(server)['id']
    config.session.wake+=1
    ids=[]
    for i in range(22):
        ids.append(capture(server,raw=str(i)*100)['id'])
    result=(await server.call_tool('recent_observations',{}))['entries']
    assert len(result)==20 and [r['id'] for r in result]==list(reversed(ids[-20:]))
    assert old not in [r['id'] for r in result]
    assert result[0]['preview']==('21'*100)[:80]
    assert set(result[0])=={'id','tool','at','status','preview','citable'}  # citable: brief 77 fix 3
    assert result[0]['tool']=='tool:fixture.read' and result[0]['status']=='delivered'
    assert (await server.call_tool('recent_observations',{'limit':1}))['entries']==result[:1]
    assert (await server.call_tool('recent_observations',{'limit':21}))['failed_check']=='bad_limit'
    config.limits.max_inline_bytes=1
    blob=(await server.call_tool('observe',{'raw':'large'}))['id']
    newest=(await server.call_tool('recent_observations',{'limit':1}))['entries'][0]
    assert newest['id']==blob and newest['preview']=='<blob>' and newest['tool']=='model_report'


@pytest.mark.asyncio
async def test_union_duplicate_links_and_durability(config,monkeypatch):
    from mind_server import server_io
    config.layers.L2=True
    server=MindServer(config)
    a=capture(server,channel='subagent:fixture')['id']
    b=capture(server,event=dict(client='test',conversation='c',call='2',part=0))['id']
    real=server_io.os.fsync
    syncs=[]
    def fsync(fd):
        syncs.append(fd)
        real(fd)
    monkeypatch.setattr(server_io.os,'fsync',fsync)
    per=(await server.call_tool('propose',proposal('percept',[a,b,b])))['id']
    assert len(rows(server,'links'))==3 and len({r['id'] for r in rows(server,'links')})==3
    assert len(syncs)>=5
    before={p.name:p.read_bytes() for p in server.store.root.glob('*.jsonl')}
    belief=(await server.call_tool('propose',proposal('belief',[per])))['id']
    assert rows(server,'beliefs')[-1]['carried_types']==['direct_observation','subagent_report']
    assert rows(server,'beliefs')[-1]['id']==belief
    assert all((server.store.root/name).read_bytes().startswith(data) for name,data in before.items())


@pytest.mark.asyncio
async def test_protocol_array_and_refusals(config):
    from mcp.shared.memory import create_connected_server_and_client_session
    server=MindServer(config)
    obs=capture(server)['id']
    async with create_connected_server_and_client_session(server) as client:
        answer=await client.call_tool('recent_observations',{})
        assert not answer.isError and json.loads(answer.content[0].text)['entries'][0]['id']==obs
        refusal=await client.call_tool('recent_observations',{'limit':21})
        assert not refusal.isError and refusal.structuredContent['failed_check']=='bad_limit'
        inspected=await client.call_tool('inspect',{'id':obs})
        assert not inspected.isError and inspected.structuredContent['record']['id']==obs
