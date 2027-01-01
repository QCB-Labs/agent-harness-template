import json
from pathlib import Path

import pytest
from mind_server.config import load_config

EXAMPLE = Path(__file__).parents[1] / 'config.example.json'


def test_paths_and_strict_config(tmp_path):
    data = json.loads(EXAMPLE.read_text())
    path = tmp_path / 'config.json'
    path.write_text(json.dumps(data))
    config = load_config(path)
    assert config.paths.ledgers == str(tmp_path / 'ledgers')
    for section in (data, data['session'], data['bind'], data['paths'], data['limits'], data['layers'], data['channels']['memory']):
        section['unknown'] = True
        path.write_text(json.dumps(data))
        with pytest.raises(ValueError):
            load_config(path)
        del section['unknown']


@pytest.mark.parametrize('channel', ['memory', 'model_report'])
def test_external_channels_cannot_be_own(tmp_path, channel):
    data = json.loads(EXAMPLE.read_text())
    data['channels'][channel]['own'] = True
    path = tmp_path / 'config.json'
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match='own: false'):
        load_config(path)
