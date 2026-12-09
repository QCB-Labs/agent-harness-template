import pytest
from mind_server.server import MindServer
from mind_server.store import Refused
from test_t4 import proposal
from test_t8_wake import records


@pytest.mark.asyncio
async def test_live_integrity_soft_gate(config):
    config.layers.L2 = True
    server = MindServer(config)
    observation = server.observe(raw='original evidence')['id']
    percept = server.propose(**proposal('percept', [observation]))['id']
    server.seal([], 'first', 'no debts')
    config.session.wake += 1
    path = server.store.root/'observations.jsonl'
    path.write_bytes(path.read_bytes().replace(b'original evidence', b'changed! evidence'))
    try:
        identity = await server.call_tool('whoami', {})
        assert any(f['kind'] == 'prefix_hash' for f in identity['findings'])
        assert server.store.integrity_findings
        before = {p.name:p.read_bytes() for p in server.store.root.glob('*.jsonl') if p.stem != 'audit'}
        for name, args in [('propose', proposal('belief',[percept])), ('observe',dict(raw='no')), ('seal',dict(keep=[],learned='no',not_owed='no'))]:
            answer = await server.call_tool(name,args)
            assert answer['failed_check'] == 'integrity_failed'
        answer = await server.call_tool('recall', dict(query='nothing matches this'))
        assert answer['degraded'] and 'null_token' not in answer
        again = await server.call_tool('recall', dict(query='nothing matches this'))
        assert again['wake_bytes_left'] < answer['wake_bytes_left']
        assert before == {p.name:p.read_bytes() for p in server.store.root.glob('*.jsonl') if p.stem != 'audit'}
    finally:
        server.store.close()


def test_preseal_reverifies_without_whoami(config):
    server = MindServer(config)
    server.observe(raw='original evidence')
    server.seal([], 'first', 'no debts')
    config.session.wake += 1
    path = server.store.root/'observations.jsonl'
    path.write_bytes(path.read_bytes().replace(b'original evidence',b'changed! evidence'))
    try:
        with pytest.raises(Refused) as error:
            server.seal([], 'no', 'no')
        assert error.value.check == 'integrity_failed'
    finally:
        server.store.close()
