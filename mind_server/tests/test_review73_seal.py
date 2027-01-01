import json
from pathlib import Path
import pytest
from mind_server.server import MindServer
from mind_server.store import Refused
from test_t8_wake import accepted, damaged_unsealed, records, restart


def test_seal_words_external_through_percept(config):
    from test_t4 import proposal
    config.layers.L2 = True
    server = MindServer(config)
    try:
        seal = server.seal([], 'model assertion', 'no debts')['seal']
        observation = next(r for r in records(server, 'observations') if r['id'] == seal)
        assert observation['external_origin']
        assert observation['authority'] == dict(instruction=False, factual_evidence=False)
        percept = server.propose(**proposal('percept', [seal]))['id']
        belief = server.propose(**proposal('belief', [percept]))['id']
        assert next(r for r in records(server, 'beliefs') if r['id'] == belief)['external_origin']
    finally:
        server.store.close()
