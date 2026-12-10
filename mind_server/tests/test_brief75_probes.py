import json
from pathlib import Path
import pytest
from mind_server.config import load_config
from mind_server.server import MindServer
from mind_server.writer import WriterLock
from mind_server.probes import probe_copy
from mind_server.capture_http import register
from mind_server.sweep import sweep


def test_probe_copy_writes_and_capture_stay_in_copy(config, config_path, tmp_path):
    server = MindServer(config)
    server.seal([], learned='Source fixture sealed', not_owed='NONE', checked='No fixture obligations')
    server.store.close()
    before = {p.name:p.read_bytes() for p in (Path(config.paths.ledgers)/config.agent).glob('*.jsonl')}
    target = tmp_path / 'probe'
    with WriterLock(Path(config.paths.ledgers)/config.agent):
        result = probe_copy(config, config_path, target)
    original_id = json.loads((Path(config.paths.install)/'server-id.json').read_bytes())['server_id']
    assert result['server_id'] != original_id
    copied = load_config(target/'config.json')
    assert copied.session.wake == config.session.wake + 1
    copied.ingest.keys['test'].can = ['wake']
    copied.capture.sweeper = 'fixture'
    probe = MindServer(copied)
    try:
        assert probe.whoami()['passed']
        assert 'id' in probe.observe(raw='isolated probe')
        transcript = target/'capture/probe.jsonl'
        transcript.write_text(json.dumps(dict(step=1, call='p', tool='fixture.read', result='probe result'))+'\n')
        register(probe.store, 'test', dict(wake=copied.session.wake, conversation='probe-only', client='fixture', transcript=str(transcript)))
        assert sweep(probe.store, copied.session.wake) == []
        assert 'probe result' in (probe.store.root/'observations.jsonl').read_text()
        assert not (Path(config.paths.state)/'wakes.json').exists()
    finally:
        probe.store.close()
    after = {p.name:p.read_bytes() for p in (Path(config.paths.ledgers)/config.agent).glob('*.jsonl')}
    assert after == before


def test_probe_copy_overlap_refused(config, config_path):
    with pytest.raises(ValueError, match='overlap'):
        probe_copy(config, config_path, Path(config.paths.state)/'nested')
