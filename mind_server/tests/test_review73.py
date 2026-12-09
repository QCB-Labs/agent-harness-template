import json
from pathlib import Path
import pytest
from mind_server.server import MindServer
from mind_server.store import Refused
from test_t8_wake import accepted, damaged_unsealed, records, restart


def test_acceptance_not_inherited(config):
    server = damaged_unsealed(config)
    server.whoami()
    server.store.close()
    accepted(config)
    server = MindServer(config)
    server.whoami()
    server.seal([], 'accepted closing', 'no debts')
    server.store.close()
    path = Path(config.paths.ledgers) / config.agent / 'observations.jsonl'
    path.write_bytes(path.read_bytes().replace(b'unsealed', b'redamaged'))
    config.session.wake += 1
    server = MindServer(config)
    try:
        server.whoami()
        with pytest.raises(Refused, match='Repair'):
            server.seal([], 'must refuse', 'no debts')
    finally:
        server.store.close()


def test_accepted_start_can_append_then_seal(config):
    server = damaged_unsealed(config)
    server.whoami()
    server.store.close()
    accepted(config)
    server = MindServer(config)
    try:
        server.observe(raw='ordinary append before whoami')
        server.whoami()
        assert server.store.accepted
        assert server.seal([], 'normal closing', 'no debts')['manifest']
    finally:
        server.store.close()


def test_acceptance_covers_auxiliary_bytes(config):
    server = MindServer(config)
    server.observe(raw='x' * (config.limits.max_inline_bytes + 1))
    server.store.close()
    name = accepted(config)
    data = json.loads((Path(config.paths.state) / name).read_bytes())
    assert {'canaries', 'foundation_pin', 'manifest_anchor', 'blobs'} <= data['auxiliary'].keys()
    assert data['auxiliary']['blobs']

