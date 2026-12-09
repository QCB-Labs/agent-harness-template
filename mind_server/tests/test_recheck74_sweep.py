import json
from pathlib import Path
import pytest
from mind_server.server import MindServer
from mind_server.capture_http import register
from mind_server.sweep import sweep, drain
from test_t8_wake import records

@pytest.mark.parametrize('crash', ['gap','reset','advance','none'])
@pytest.mark.parametrize('size', ['short','long'])
def test_replacement_restart(config, tmp_path, monkeypatch, crash, size):
    import mind_server.sweep as mod
    config.capture.sweeper='fixture'; config.capture.transcripts=str(tmp_path)
    config.ingest.keys['test'].can=['wake']
    f=tmp_path/'transcript.jsonl'
    def data(word, n):
        return b''.join((json.dumps(dict(step=i, call=str(i), tool='fixture.read', result=word))+'\n').encode() for i in range(n))
    f.write_bytes(data('A',3))
    s=MindServer(config)
    try:
        register(s.store,'test',dict(wake=config.session.wake, conversation='c',client='fixture',transcript=str(f)))
        sweep(s.store, config.session.wake)
        f.write_bytes(data('longer B' if size=='long' else 'B', 4 if size=='long' else 2))
        original_atomic=mod.atomic; original_audit=s.store.audit
        fired=False
        def atomic(p, value):
            nonlocal fired
            c=value.get('c',{})
            if not fired and ((crash=='gap' and c.get('offset')==0) or (crash=='reset' and c.get('offset')==0) or (crash=='advance' and c.get('offset',0)>0)):
                fired=True
                if crash!='gap': original_atomic(p,value)
                raise RuntimeError('crash')
            original_atomic(p,value)
        with monkeypatch.context() as m:
            m.setattr(mod,'atomic',atomic)
            if crash!='none':
                with pytest.raises(RuntimeError): sweep(s.store,config.session.wake)
            else: sweep(s.store,config.session.wake)
        s.store.close(); s=MindServer(config)
        sweep(s.store,config.session.wake)
        gaps=[r['gap'] for r in records(s,'audit') if r.get('gap',{}).get('reason')=='transcript_changed']
        assert len(gaps)==1 and gaps[0]['generation']==0
        assert gaps[0]['offset']>0 and gaps[0]['prefix_sha256']
        cursor=json.loads((Path(config.paths.state)/'cursors.json').read_bytes())['c']
        assert cursor['generation']==1 and cursor['resweep']
        assert not records(s,'refusals')
        assert drain(s.store)['replayed']>=min(2,3)
        s.seal([], 'done','no debts')
        assert not json.loads((Path(config.paths.state)/'cursors.json').read_bytes())['c'].get('resweep')
    finally: s.store.close()

def test_repeated_replacements(config,tmp_path):
    config.capture.sweeper='fixture'; config.capture.transcripts=str(tmp_path); config.ingest.keys['test'].can=['wake']
    f=tmp_path/'x.jsonl'; a=b'{"step":1,"call":"one","tool":"fixture.read","result":"A"}\n'; b=a.replace(b'"A"',b'"B"')
    f.write_bytes(a); s=MindServer(config)
    try:
        register(s.store,'test',dict(wake=config.session.wake,conversation='c',client='fixture',transcript=str(f)))
        sweep(s.store,config.session.wake)
        assert sweep(s.store,config.session.wake)==[]
        for raw in (b,a,b):
            f.write_bytes(raw); sweep(s.store,config.session.wake)
        gaps=[r['gap'] for r in records(s,'audit') if r.get('gap',{}).get('reason')=='transcript_changed']
        assert [g['generation'] for g in gaps]==[0,1,2]
    finally: s.store.close()
