import json
import pytest
from pathlib import Path
from mind_server.server import MindServer
from test_t8_wake import accepted, damaged_unsealed, records


def test_acceptance_binds_canary_registry_bytes(config):
    server = damaged_unsealed(config)
    path = Path(config.paths.install) / 'canaries.json'
    anchors = json.loads(path.read_bytes())
    anchors['percepts'] = 'a' * 64
    path.write_text(json.dumps(anchors))
    server.whoami()
    server.store.close()
    accepted(config)
    anchors['percepts'] = 'b' * 64
    path.write_text(json.dumps(anchors))
    server = MindServer(config)
    result = server.whoami()
    assert len(records(server, 'manifests')) == 1
    assert any(f['kind'] == 'recovery_blocked' for f in result['findings'])
    assert not any(f.get('status') == 'accepted' for f in result['findings'])
    server.store.close()


def test_missing_observation_anchor_with_records_fails_closed(config):
    server = MindServer(config)
    server.observe(raw='durable evidence')
    root = server.store.root
    server.store.close()

    path = Path(config.paths.install) / 'canaries.json'
    anchors = json.loads(path.read_bytes())
    del anchors['observations']
    path.write_text(json.dumps(anchors))
    before = {p.name: p.read_bytes() for p in root.glob('*.jsonl')}
    server = MindServer(config)
    assert server.store.integrity_failed
    assert any(f['kind'] == 'required_canary_failed' for f in server.whoami()['findings'])
    assert before == {p.name: p.read_bytes() for p in root.glob('*.jsonl')}
    server.store.close()


@pytest.mark.asyncio
async def test_keep_refusal_after_record_is_audited(config, monkeypatch):
    from test_t4 import proposal
    from mind_server.store import Refused
    config.layers.L2 = True
    server = MindServer(config)
    observation = server.observe(raw='evidence')['id']
    percept = server.propose(**proposal('percept', [observation]))['id']
    original = server.store.append
    def refusing_link(ledger, record, prefix, **kwargs):
        if ledger == 'links':
            raise Refused('id_collision', 'Simulated refused link after durable proposal.')
        return original(ledger, record, prefix, **kwargs)
    monkeypatch.setattr(server.store, 'append', refusing_link)
    result = await server.call_tool('seal', dict(keep=[proposal('episode', [percept])],
                                               learned='words', not_owed='no debts'))
    assert result['failed_check'] == 'keep_refused'
    episode = records(server, 'episodes')[-1]
    audit = records(server, 'audit')[-1]
    assert audit['call'] == 'seal' and audit['landed'] == [episode['id']]
    assert len(audit['refused']) == 1 and not records(server, 'manifests')
    server.store.close()
