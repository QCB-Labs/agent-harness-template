import json
from pathlib import Path
import pytest
from mind_server.server import MindServer
from mind_server.config import Capture
from mind_server.observations import ingest
from mind_server.state import read_state
from mind_server.integrity import atomic

def setup(server,tmp_path,lines):
    file=tmp_path/'fixture.jsonl'
    file.write_bytes(b''.join((json.dumps(r)+'\n').encode() for r in lines))
    server.config.capture=Capture(sweeper='fixture',transcripts=str(tmp_path))
    server.config.session.session = 'c'
    atomic(Path(server.config.paths.state)/'wakes.json',{'c':dict(wake=server.config.session.wake,conversation='c',client='fixture',transcript='fixture.jsonl')})
    return file

def step(number,tool='fixture.read',result='value',call=None):
    return dict(step=number,call=str(number) if call is None else call,tool=tool,result=result)

def captured(server):
    return [r for r in read_state(server.store)[0].values() if r.get('event')]

@pytest.mark.parametrize('case',['once','partial','missing','cutoff','ignored','resolution','unconfirmed','restart'])
def test_fixture_drain(config,tmp_path,case):
    from mind_server.sealing import drain
    server=MindServer(config)
    lines=[step(1),step(2)]
    if case=='cutoff': lines=[step(1),step(2,'mind.seal',result={'seal':'obs_fixture','manifest':'man_fixture'}),step(3)]
    if case=='ignored': lines=[step(1,'mind.observe'),step(2,'ignored'),step(3)]
    if case=='resolution': lines=[step(1,result=None),step(2)]
    file=setup(server,tmp_path,lines)
    if case=='ignored': server.config.capture.ignore_tools=['ignored']
    if case=='partial':
        with file.open('ab') as stream: stream.write(b'{"step":3')
    if case=='missing': file.unlink()
    if case=='unconfirmed':
        ingest(server.store,key='test',channel='tool:fixture.read',source={'kind':'site'},event=dict(client='fixture',conversation='c',call='1',part=0),status='generated',route='boundary',raw='value')
        file.write_bytes(b'')
    try:
        result=drain(server.store)
        assert result['capture']==('incomplete' if case in ('missing', 'unconfirmed') else 'complete')
        if case=='missing': assert result['gaps']
        elif case=='unconfirmed': assert result['unconfirmed']==1 and captured(server)[0]['status']=='unconfirmed'
        else:
            assert len(captured(server))==(1 if case in ('cutoff','ignored') else 2)
            before=len(captured(server)); again=drain(server.store)
            assert len(captured(server))==before
            if case=='resolution':
                with file.open('ab') as stream: stream.write((json.dumps(step(3,result='arrived',call='1'))+'\n').encode())
                drain(server.store)
                state=captured(server)
                assert any(r.get('resolves') for r in state)
            if case=='restart':
                server.store.close(); server=MindServer(config)
                assert drain(server.store)==result
    finally: server.store.close()

@pytest.mark.asyncio
async def test_recovered_registered_wake(config,tmp_path,monkeypatch):
    from mind_server import sealing
    from mind_server.capture_http import register
    config.ingest.keys['test'].can = ['wake']
    server = MindServer(config)
    setup(server, tmp_path, [step(1)])
    previous_wake = config.session.wake
    def interrupt(*args, **kwargs):
        raise OSError('interrupted')

    with monkeypatch.context() as patch:
        patch.setattr(sealing, 'checkpoint', interrupt)
        with pytest.raises(OSError, match='interrupted'):
            server.seal([], 'learned', 'nothing')
    server.store.close()
    config.session.wake += 1
    server=MindServer(config)
    try:
        assert config.session.wake == previous_wake
        assert dict(kind='missing_seal', wake=previous_wake) in server.whoami()['findings']
        register(server.store, 'test', dict(wake=previous_wake + 1,
            conversation='next', client='fixture', transcript='next.jsonl'))
        result = await server.call_tool('whoami', {})
        assert not result['passed']
        assert dict(kind='missing_seal', wake=previous_wake) in result['findings']
        seals=[r['content']['seal'] for r in read_state(server.store)[0].values() if 'seal' in r.get('content',{})]
        assert seals and seals[0]['recovered'] and seals[0]['drained']['sweep']==1
    finally: server.store.close()


@pytest.mark.parametrize('case',['durability','partial_complete','late_confirmation','late_arrival','error_memory'])
def test_sweep_edges(config,tmp_path,monkeypatch,case):
    from mind_server.sealing import drain
    from mind_server import observations
    server=MindServer(config)
    file=setup(server,tmp_path,[step(1)])
    try:
        if case=='durability':
            def fail(*args,**kwargs): raise OSError('fixture disk failure')
            with monkeypatch.context() as patch:
                patch.setattr(observations,'trusted_ingest',fail)
                result=drain(server.store)
            assert result['capture']=='incomplete'
            cursor=Path(config.paths.state)/'cursors.json'
            assert not cursor.exists() or json.loads(cursor.read_bytes()).get('c',{}).get('offset',0)==0
            assert not captured(server)
            assert drain(server.store)['sweep']==1
        elif case=='partial_complete':
            file.write_bytes(b'{"step":1,"call":"1","tool":"fixture.read","result":"value"}')
            assert drain(server.store)['sweep']==0
            with file.open('ab') as stream: stream.write(b'\n')
            assert drain(server.store)['sweep']==1
        elif case=='error_memory':
            config.memory_tools=['fixture.read']
            file.write_bytes((json.dumps(dict(step=1,call='1',tool='fixture.read',error='cancelled'))+'\n').encode())
            assert drain(server.store)['failed']==1
            row=captured(server)[0]
            assert row['content']['raw']=='cancelled' and row['external_origin']
            assert row['provenance']['source']['kind']=='self'
        else:
            file.write_bytes(b'')
            event=dict(client='fixture',conversation='c',call='1',part=0)
            request=dict(key='test',channel='tool:fixture.read',source={'kind':'site'},event=event,status='generated',route='boundary',raw='value')
            if case=='late_confirmation':
                ingest(server.store,**request)
                assert drain(server.store)['unconfirmed']==1
            server.seal([], 'fixture', 'fixture')
            if case=='late_confirmation': request['status']='delivered'; request['route']='hook'
            else: request['status']='delivered'
            ingest(server.store,**request)
            config.session.wake+=1
            server.store.close(); server=MindServer(config)
            result=drain(server.store)
            assert result['late_arrivals']==1
            if case=='late_confirmation': assert result['late_confirmations']==1
            assert result==drain(server.store)
    finally: server.store.close()
